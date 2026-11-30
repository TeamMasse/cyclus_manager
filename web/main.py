# import plotly.graph_objects as go
import os
import json
from nicegui import events, app, ui
import httpx2
from fastapi.responses import Response
import redis.asyncio as redis
import re
import math
import time

# --- Global State ---
# This holds the live telemetry data for all ergometers
live_data = {}
data_version = {}
for key in json.loads(os.getenv("ERGOMETERS_CONFIG", "{}")).keys():
    live_data[key] = {
        "time": [],
        "distance": [],
        "crank_rotations": [],
        "work": [],
        "cadence": [],
        "heart_rate": [],
        "speed": [],
        "transmission": [],
        "pedal_force": [],
        "power": [],
        "inclination": [],
        "work_per_heatbeat": [],
        "virtual_chainring": [],
        "virtual_sprocket": [],
    }
    data_version[key] = 0
start_time = math.floor(time.time() * 1000.0)

# --- Background Task: Listen to Redis ---
async def redis_listener():
    """
    Runs in the background, reading Redis and updating the global state.
    """

    r = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    pubsub = r.pubsub()

    # Subscribe to all telemetry channels using a wildcard pattern
    await pubsub.psubscribe("ergo/telemetry/*")
    print("NiceGUI connected to Redis telemetry stream.")

    try:
        async for message in pubsub.listen():
            if message["type"] == "pmessage":
                # Extract which ergo this is from the channel name
                channel = message["channel"].decode("utf-8")
                label = channel.split("/")[-1]  # e.g., "Ergo1"

                # Assume your Controller publishes JSON like: {"watts": 250, "rpm": 90}
                raw_data = message["data"].decode("utf-8")
                #print(f"Received telemetry for {label}: {raw_data}")
                telemetry = raw_data[7:].split(
                    ","
                )  # Adjust parsing based on your actual data format

                # Update global state
                if label in live_data:
                    live_data[label]["time"].append(int(telemetry[0]))
                    live_data[label]["distance"].append(float(telemetry[1]))
                    live_data[label]["crank_rotations"].append(float(telemetry[2]))
                    live_data[label]["work"].append(float(telemetry[3]))
                    live_data[label]["cadence"].append(float(telemetry[4]))
                    live_data[label]["heart_rate"].append(float(telemetry[5]))
                    live_data[label]["speed"].append(float(telemetry[6]))
                    live_data[label]["transmission"].append(float(telemetry[7]))
                    live_data[label]["pedal_force"].append(float(telemetry[8]))
                    live_data[label]["power"].append(float(telemetry[9]))
                    live_data[label]["inclination"].append(float(telemetry[10]))
                    live_data[label]["work_per_heatbeat"].append(float(telemetry[11]))
                    live_data[label]["virtual_chainring"].append(int(telemetry[12]))
                    live_data[label]["virtual_sprocket"].append(int(telemetry[13]))
                    data_version[label] += 1

                    if len(live_data[label]["time"]) > 3600:
                        live_data[label]["time"].pop(0)
                        live_data[label]["distance"].pop(0)
                        live_data[label]["crank_rotations"].pop(0)
                        live_data[label]["work"].pop(0)
                        live_data[label]["cadence"].pop(0)
                        live_data[label]["heart_rate"].pop(0)
                        live_data[label]["speed"].pop(0)
                        live_data[label]["transmission"].pop(0)
                        live_data[label]["pedal_force"].pop(0)
                        live_data[label]["power"].pop(0)
                        live_data[label]["inclination"].pop(0)
                        live_data[label]["work_per_heatbeat"].pop(0)
                        live_data[label]["virtual_chainring"].pop(0)
                        live_data[label]["virtual_sprocket"].pop(0)

    except Exception as e:
        print(f"Redis listener crashed: {e}")


app.on_startup(redis_listener)

app.colors(
    primary="#575757",
    secondary="#26a69a",
    accent="#2732b0",
    dark="#1e1e1e",
    dark_page="#121212",
    positive="#21ba45",
    negative="#c10015",
    info="#31ccec",
    warning="#ff0000",
)


DEFAULT_LEGEND_SELECTED = {
    "Distance": False,
    "Crank Rotations": False,
    "Work": False,
    "Cadence": True,
    "Heart Rate": True,
    "Speed": True,
    "Transmission": False,
    "Pedal Force": False,
    "Power": True,
    "Inclination": False,
}


def page_header_title(title):
    """
    Creates a header for the page.

    :param title: The title for the page
    """
    ui.dark_mode(True)
    ui.page_title("Cyclus Manager")

    # Header with toggle button for the left drawer
    with ui.header():
        ui.button(on_click=lambda: left_drawer.toggle(), icon="menu")
        ui.label(title).style("font-size: 24px;")

    # Left drawer with navigation links
    with ui.left_drawer(fixed=True).props("width=100") as left_drawer:
        ui.link("Home", "/").style(
            "display: block; margin-bottom: 5px; color: white; text-decoration-line: none"
        )
        ui.link("Settings", "/settings").style(
            "display: block; margin-bottom: 5px; color: white; text-decoration-line: none"
        )
        ui.link("Athletes", "/athletes").style(
            "display: block; margin-bottom: 5px; color: white; text-decoration-line: none"
        )
        ui.link("Bikes", "/bikes").style(
            "display: block; margin-bottom: 5px; color: white; text-decoration-line: none"
        )
        ui.link("Training Plans", "/training_plans").style(
            "display: block; margin-bottom: 5px; color: white; text-decoration-line: none"
        )
        ui.link("Training Sessions", "/training_sessions").style(
            "display: block; margin-bottom: 5px; color: white; text-decoration-line: none"
        )

def create_api_table(api_url: str, fields: list):
    """
    Creates a NiceGUI editable table linked to a REST API.

    :param api_url: The base endpoint for the resource (e.g., 'http://localhost:8000/api/athletes')
    :param fields: List of dicts defining columns, e.g., [{'name': 'age', 'label': 'Age', 'type': 'number'}]
    """

    # 1. Transform the provided fields into NiceGUI's column format
    table_columns = []
    for f in fields:
        table_columns.append(
            {
                "name": f["name"],
                "label": f["label"],
                "field": f["name"],
                "align": f.get("align", "left"),
                "sortable": f.get("sortable", True),
            }
        )

    # Initialize the table empty
    table = ui.table(columns=table_columns, rows=[], row_key="id").classes("w-full")

    # 2. Dynamically build the Vue Template for the table body
    body_html = """
    <q-tr :props="props">
        <q-td auto-width>
            <q-btn size="sm" color="warning" round dense icon="delete"
                @click="() => $parent.$emit('delete', props.row)"
            />
        </q-td>
    """

    for f in fields:
        field_name = f["name"]
        col_type = f.get("type", "text")
        editable = f.get("editable", True)

        if col_type == "action":
            body_html += f"""
            <q-td key="{field_name}" :props="props">
                <q-btn
                    size="sm"
                    color="primary"
                    label="{f['name']}"
                    @click="$parent.$emit('{field_name}', (props.row && props.row.id !== undefined) ? props.row.id : props.row)"
                />
            </q-td>
            """
            continue

        # Use different Vue inputs based on data type
        if col_type == "number":
            input_tag = '<q-input v-model.number="scope.value" type="number" dense autofocus counter @keyup.enter="scope.set" />'
        else:
            input_tag = '<q-input v-model="scope.value" dense autofocus counter @keyup.enter="scope.set" />'

        # Note: We use {{{{ }}}} to output {{ }} in the final Vue template through Python's f-string
        if not editable:
            body_html += f"""
        <q-td key="{field_name}" :props="props">
            {{{{ props.row.{field_name} ?? 'NULL' }}}}
        </q-td>
        """
        else:
            body_html += f"""
        <q-td key="{field_name}" :props="props">
            {{{{ props.row.{field_name} ?? 'NULL' }}}}
            <q-popup-edit v-model="props.row.{field_name}" v-slot="scope"
                @update:model-value="() => $parent.$emit('rename', props.row)"
            >
                {input_tag}
            </q-popup-edit>
        </q-td>
        """

    body_html += "</q-tr>"

    # 3. Add the UI slots
    with table.add_slot("header"):
        with table.row():
            table.header().props("auto-width")  # Space for the delete button
            for col in table_columns:
                with table.header(col["name"]):
                    ui.label(col["label"])

    table.add_slot("body", body_html)

    # 4. API Handlers
    async def load_data():
        try:
            async with httpx2.AsyncClient() as client:
                res = await client.get(api_url)
                res.raise_for_status()
                table.rows = res.json()
                table.update()
        except Exception as e:
            ui.notify(f"Failed to load data: {e}", color="negative")

    async def add_row() -> None:
        # Generate default data payload based on column types
        new_data = {}
        for f in fields:
            if f["name"] == "id":
                continue
            new_data[f["name"]] = f.get("default", "" if f.get("type") == "text" else 0)

        print("Adding new row with data:", new_data)
        try:
            async with httpx2.AsyncClient() as client:
                res = await client.post(api_url, json=new_data)
                res.raise_for_status()
                created_row = res.json()
                ui.notify(f"Created row: {created_row}")
                table.rows.append(created_row)
                ui.notify(
                    f'Added row with ID {created_row.get("id")}', color="positive"
                )
                table.update()
        except Exception as e:
            ui.notify(f"Failed to create: {e}", color="negative")

    async def rename(e: events.GenericEventArguments) -> None:
        row_id = e.args["id"]
        try:
            async with httpx2.AsyncClient() as client:
                res = await client.put(f"{api_url}/{row_id}", json=e.args)
                res.raise_for_status()
                for row in table.rows:
                    if row["id"] == row_id:
                        row.update(e.args)
                ui.notify(f"Updated row {row_id}", color="info")
                table.update()
        except Exception as e:
            ui.notify(f"Failed to update: {e}", color="negative")
            await load_data()  # Re-fetch to undo UI change on failure

    async def delete(e: events.GenericEventArguments) -> None:
        row_id = e.args["id"]
        try:
            async with httpx2.AsyncClient() as client:
                res = await client.delete(f"{api_url}/{row_id}")
                res.raise_for_status()
                table.rows[:] = [row for row in table.rows if row["id"] != row_id]
                ui.notify(f"Deleted row {row_id}")
                table.update()
        except Exception as e:
            ui.notify(f"Failed to delete: {e}", color="negative")

    # Add the "Add Row" button to the bottom slot
    with table.add_slot("bottom-row"):
        with table.cell().props(f"colspan={len(fields) + 1}"):
            ui.button("Add row", icon="add", color="accent", on_click=add_row).classes(
                "w-full"
            )

    # Bind events
    table.on("rename", rename)
    table.on("delete", delete)
    for f in fields:
        if f.get("type") == "action":
            table.on(f["name"], f["handler"])

    # Use a timer to trigger the initial data load right after the UI renders
    ui.timer(0, load_data, once=True)

    return table, load_data

async def sent_command(api_url: str, command: str | None = None):
    async with httpx2.AsyncClient() as client:
        res = await client.post(str(api_url), json={"command": command})
        res.raise_for_status()
        return res.json()
    
async def sent_load_plan_command(api_url: str, plan_id: int):
    async with httpx2.AsyncClient() as client:
        res = await client.post(str(api_url), json={"plan_id": plan_id})
        res.raise_for_status()
        return res.json()


@app.get("/training_sessions/{session_id}/download")
async def download_training_session(session_id: int):
    async with httpx2.AsyncClient() as client:
        res = await client.get(
            f"http://api:8000/training_sessions/{session_id}/download"
        )
        return Response(
            content=res.content,
            status_code=res.status_code,
            media_type=res.headers.get("content-type"),
            headers={
                key: value
                for key, value in res.headers.items()
                if key.lower() == "content-disposition"
            },
        )


class WorkoutNode:
    """Base class for all workout components."""

    def __add__(self, other):
        # Overload the '+' operator to combine intervals
        if isinstance(self, Sequence):
            return Sequence(self.items + [other])
        return Sequence([self, other])

    def __mul__(self, count: int):
        # Overload the '*' operator (e.g., Interval * 3)
        return Repeat(count, self)

    def __rmul__(self, count: int):
        # Overload reverse '*' (e.g., 3 * Interval)
        return Repeat(count, self)

    def flatten(self):
        pass

    def __sub__(self, other):
        pass



LOAD_TYPE_CODES = {"W": 5, "N": 4, "I": 6}
LOAD_TYPE_MARKERS = {code: marker for marker, code in LOAD_TYPE_CODES.items()}

UNIT_TYPE_CODES = {"s": 0, "S": 1, "m": 2, "M": 3, "J": 4, "j": 5}
UNIT_TYPE_MARKERS = {code: marker for marker, code in UNIT_TYPE_CODES.items()}


class Interval(WorkoutNode):  # (Assuming WorkoutNode handles +, *, and -)
    def __init__(self, duration, power_start, power_end, type_id=0, load_type=5, unit_type=0):
        self.duration = duration
        self.power_start = power_start
        self.power_end = power_end
        self.type_id = int(type_id)
        self.load_type = int(load_type)
        self.unit_type = unit_type

    def __str__(self):
        # Format the suffix
        suffix = f"_{self.type_id}" if self.type_id != 0 else ""
        load_marker = LOAD_TYPE_MARKERS[self.load_type]
        unit_marker = UNIT_TYPE_MARKERS[self.unit_type]

        # Flat loads omit the end value.
        if self.power_start == self.power_end:
            return (
                f"{self.duration}{unit_marker}@{self.power_start}"
                f"{load_marker}{suffix}"
            )

        # Ramps and waves include both load values.
        return (
            f"{self.duration}{unit_marker}@{self.power_start}-{self.power_end}"
            f"{load_marker}{suffix}"
        )

    def flatten(self):
        return [
            (
                self.duration,
                self.power_start,
                self.power_end,
                self.type_id,
                self.load_type,
                self.unit_type,
            )
        ]

    def __sub__(self, other):
        return None


class Sequence(WorkoutNode):
    """A chain of intervals, e.g., Interval + Interval"""

    def __init__(self, items: list):
        self.items = items

    def __str__(self):
        return "+".join(str(item) for item in self.items)

    def flatten(self):
        result = []
        for item in self.items:
            result.extend(item.flatten())
        return result

    def __sub__(self, other):
        if not self.items:
            return None
        new_items = list(self.items)

        # Apply the subtraction to the last item in the sequence
        last_subbed = new_items[-1] - other

        if last_subbed is None:
            new_items.pop()  # It was fully dropped
        else:
            new_items[-1] = last_subbed  # It was partially dropped

        if not new_items:
            return None
        if len(new_items) == 1:
            return new_items[0]
        return Sequence(new_items)


class Repeat(WorkoutNode):
    """A repeated block, e.g., 3 * (Interval + Interval)"""

    def __init__(self, count: int, child: WorkoutNode):
        self.count = count
        self.child = child

    def __str__(self):
        return f"{self.count}*({self.child})"

    def flatten(self):
        result = []
        for _ in range(self.count):
            result.extend(self.child.flatten())
        return result

    def __sub__(self, other):
        if self.count <= 1:
            return self.child - other

        # e.g., 3*(Work + Rest) - 1
        # Becomes: 2*(Work + Rest) + (Work + Rest - 1)
        remaining_repeat = Repeat(self.count - 1, self.child)
        last_iteration_subbed = self.child - other

        return remaining_repeat + last_iteration_subbed


@ui.page("/")
async def page():
    page_header_title("Cyclus Manager")

    ERGOMETERS_CONFIG = json.loads(os.getenv("ERGOMETERS_CONFIG", "{}"))
    legend_state = {}

    def ensure_legend_state(ergo_key: str) -> dict:
        if ergo_key not in legend_state:
            legend_state[ergo_key] = dict(DEFAULT_LEGEND_SELECTED)
        return legend_state[ergo_key]
    
    def build_chart_options(ergo_key: str) -> dict:
        data_distance = list(zip([t*10 + start_time for t in live_data[ergo_key]["time"]], live_data[ergo_key]["distance"]))
        data_crank_rotations = list(zip([t*10 + start_time for t in live_data[ergo_key]["time"]], live_data[ergo_key]["crank_rotations"]))
        data_work = list(zip([t*10 + start_time for t in live_data[ergo_key]["time"]], live_data[ergo_key]["work"]))
        data_cadence = list(zip([t*10 + start_time for t in live_data[ergo_key]["time"]], live_data[ergo_key]["cadence"]))
        data_heart_rate = list(zip([t*10 + start_time for t in live_data[ergo_key]["time"]], live_data[ergo_key]["heart_rate"]))
        data_speed = list(zip([t*10 + start_time for t in live_data[ergo_key]["time"]], live_data[ergo_key]["speed"]))
        data_transmission = list(zip([t*10 + start_time for t in live_data[ergo_key]["time"]], live_data[ergo_key]["transmission"]))
        data_pedal_force = list(zip([t*10 + start_time for t in live_data[ergo_key]["time"]], live_data[ergo_key]["pedal_force"]))
        data_power = list(zip([t*10 + start_time for t in live_data[ergo_key]["time"]], live_data[ergo_key]["power"]))
        data_inclination = list(zip([t*10 + start_time for t in live_data[ergo_key]["time"]], live_data[ergo_key]["inclination"]))
        return {
            "legend": {
                "bottom": 0,
                "left": 'center'
            },
            "grid": {
                "left": 10,
                "right": 10,
                "top": 10,
                "containLabel": True,
            },
            "xAxis": {"type": "time"},
            "yAxis": {"type": "value"},
            "legend": {
                "textStyle": {"color": "gray"},
                "selected": ensure_legend_state(ergo_key),
            },
            "series": [
                {
                    "type": "line",
                    "name": "Distance",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_distance,
                },
                {
                    "type": "line",
                    "name": "Crank Rotations",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_crank_rotations,
                },
                {
                    "type": "line",
                    "name": "Work",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_work,
                },
                {
                    "type": "line",
                    "name": "Cadence",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_cadence,
                },
                {
                    "type": "line",
                    "name": "Heart Rate",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_heart_rate,
                },
                {
                    "type": "line",
                    "name": "Speed",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_speed,
                },
                {
                    "type": "line",
                    "name": "Transmission",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_transmission,
                },
                {
                    "type": "line",
                    "name": "Pedal Force",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_pedal_force,
                },
                {
                    "type": "line",
                    "name": "Power",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_power,
                },
                {
                    "type": "line",
                    "name": "Inclination",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_inclination,
                },
            ],
        }

    chart_state = {}
    with ui.row().classes("w-full"):
        async with httpx2.AsyncClient() as client:
            res = await client.get(str("http://api:8000/bicycles"))
            res.raise_for_status()
            bicycle_options = {}
            for bicycle in res.json():
                bicycle_options[bicycle["id"]] = f"{bicycle['label']}"

        async with httpx2.AsyncClient() as client:
            res = await client.get(str("http://api:8000/users"))
            res.raise_for_status()
            athlete_options = {}
            for athlete in res.json():
                athlete_options[athlete["id"]] = (
                    f"{athlete['first_name']} {athlete['last_name']}"
                )
        
        async with httpx2.AsyncClient() as client:
            res = await client.get(str("http://api:8000/training_plans"))
            res.raise_for_status()
            training_plan_options = {}
            for plan in res.json():
                training_plan_options[plan["id"]] = f"{plan['label']}"

        for key, ip in ERGOMETERS_CONFIG.items():
            with ui.card().classes("flex-1"):
                #title row
                with ui.row().classes("w-full items-center"):
                    ui.label(f"{key}").style("font-size: 24px;")
                    ui.label(f"{ip.split(':')[0]}").style("font-size: 14px; color: gray;")

                    async def check_slave(k=key):
                        result = await sent_command(
                            f"http://api:8000/api/ergometers/{k}/command", command="slave?"
                        )
                        return int(result["response"][-1:])

                    slave_state = {}
                    slave_state[key] = 0
                    try:
                        slave_state[key] = await check_slave(key)
                    except Exception as e:
                        print(f"Error checking slave state for {key}: {e}")

                    async def set_slave(k=key):
                        result = await sent_command(
                            f"http://api:8000/api/ergometers/{k}/command", command="slave=3"
                        )
                        ui.notify(str(result))
                        await update_slave_labels()
                        
                    async def set_free(k=key):
                        result = await sent_command(
                            f"http://api:8000/api/ergometers/{k}/command", command="slave=0"
                        )
                        ui.notify(str(result))
                        await update_slave_labels()

                    async def set_time(k=key):
                        result = await sent_command(
                            f"http://api:8000/api/ergometers/{k}/time"
                        )
                        ui.notify(str(result))

                    async def ping(k=key):
                        try:
                            result = await sent_command(
                                f"http://api:8000/api/ergometers/{k}/command", command="vers?"
                            )
                        except Exception as e:
                            ping_dot.style(replace=f"font-size: 80px; line-height: 0; height: 0; overflow: visible; color: red;")
                            return
                        reachable = str(result["response"]).__contains__("4.")
                        ping_dot.style(replace=f"font-size: 80px; line-height: 0; height: 0; overflow: visible; color: {'green' if reachable else 'red'};")

                    ui.space()
                    ping_dot = ui.label("•").style("font-size: 80px; line-height: 0; height: 0; overflow: visible; color: red;")
                    ui.timer(5, lambda k=key: ping(k))
                    ui.button("Set time", on_click=set_time)
                    free_label = ui.label("free").style(f"color: {"gray" if slave_state[key]!=0 else "green"};")
                    ui.switch(on_change=lambda e, k=key: set_slave(k) if e.value else set_free(k)).props("color=secondary").classes("q-mr-sm")
                    slave_label = ui.label("slave").style(f"color: {"gray" if slave_state[key]==0 else "red"};")

                    async def update_slave_labels():
                        try:
                            slave_state[key] = await check_slave(key)
                        except Exception as e:
                            print(f"Error checking slave state for {key}: {e}")
                        free_label.style(replace=f"color: {'green' if slave_state[key] == 0 else 'gray'};")
                        slave_label.style(replace=f"color: {'red' if slave_state[key] == 3 else 'gray'};")

                #setup row
                with ui.row().classes("w-full items-center"):
                    athlete_select = ui.select(athlete_options, label="Athlete", value=1).classes("w-50")
                    bicycle_select = ui.select(bicycle_options, label="Bike", value=1).classes("w-50")

                    async def setup(k=key, athlete_select=athlete_select, bicycle_select=bicycle_select,):
                        result = await sent_command(
                            f"http://api:8000/api/ergometers/{k}/setup?user_id={athlete_select.value}&bicycle_id={bicycle_select.value}"
                        )
                        ui.notify(str(result))

                    ui.space()
                    ui.button("Set up", on_click=setup)

                #plan row
                with ui.row().classes("w-full items-center"):
                    training_plan_select = ui.select(training_plan_options, label="Training Plan", value=1).classes("w-50")
                    
                    async def load_training_plan(k=key, training_plan_select=training_plan_select):
                        result = await sent_load_plan_command(
                            f"http://api:8000/api/ergometers/{k}/load_plan", plan_id=str(training_plan_select.value)
                        )
                        ui.notify(str(result))
                        
                    async def start_ergometry(k=key):
                        try:
                            await sent_command(
                                f"http://api:8000/api/ergometers/{k}/time"
                            )
                            await sent_command(
                                f"http://api:8000/api/ergometers/{k}/command", command="ctrl=1"
                            )
                            # await sent_command(
                            #     f"http://api:8000/api/ergometers/{k}/command", command="save=2"
                            # )
                            # not supported netzlaufwerk
                        except httpx2.HTTPStatusError as exc:
                            try:
                                error_body = exc.response.json()
                            except ValueError:
                                error_body = None
                            detail = (
                                error_body.get("detail")
                                if isinstance(error_body, dict)
                                else None
                            )
                            ui.notify(
                                f"Failed to start ergometry: {detail or exc.response.text}",
                                color="negative",
                            )
                            return

                        global live_data
                        live_data[key] = {
                            "time": [],
                            "distance": [],
                            "crank_rotations": [],
                            "work": [],
                            "cadence": [],
                            "heart_rate": [],
                            "speed": [],
                            "transmission": [],
                            "pedal_force": [],
                            "power": [],
                            "inclination": [],
                            "work_per_heatbeat": [],
                            "virtual_chainring": [],
                            "virtual_sprocket": [],
                        }
                        global start_time
                        start_time = math.floor(time.time() * 1000.0)
                        ui.notify("Ergometry started", color="positive")
                        
                    async def stop_ergometry(k=key):
                        result = await sent_command(
                            f"http://api:8000/api/ergometers/{k}/command", command="ctrl=0"
                        )
                        ui.notify(str(result))
                        
                        
                    ui.space()
                    ui.button("Load Plan", on_click=load_training_plan)
                    ui.button("Start", on_click=start_ergometry)
                    ui.button("Stop", on_click=stop_ergometry)

                echart = ui.echart(build_chart_options(key))

                def on_legend_select_changed(
                    e: events.GenericEventArguments, ergo_key=key
                ) -> None:
                    if not isinstance(e.args, dict):
                        return

                    selected = e.args.get("selected")
                    if not isinstance(selected, dict):
                        return

                    current = ensure_legend_state(ergo_key)
                    current.update(
                        {
                            str(name): bool(is_visible)
                            for name, is_visible in selected.items()
                        }
                    )
                    print(
                        f"[legend] {ergo_key} updated selection: {json.dumps(current, sort_keys=True)}"
                    )

                echart.on("chart:legendselectchanged", on_legend_select_changed)
                chart_state[key] = {
                    "chart": echart,
                    "rendered_version": data_version[key],
                }
                
                def clear_data(k=key):
                    for field in live_data[k]:
                        live_data[k][field].clear()
                    data_version[k] += 1
                    ui.notify(f"Cleared data for {k}", color="info")
                ui.button("Clear Data", on_click=lambda k=key: clear_data(k))

    def refresh_charts() -> None:
        for ergo_key, state in chart_state.items():
            if state["rendered_version"] == data_version[ergo_key]:
                continue

            #print(f"[refresh] {ergo_key} data_version={data_version[ergo_key]} legend={json.dumps(ensure_legend_state(ergo_key), sort_keys=True)}")
            chart = state["chart"]
            new_options = build_chart_options(ergo_key)
            chart.options.update(new_options)
            chart.update()
            state["rendered_version"] = data_version[ergo_key]

    # Throttle redraws to at most one update per second, while still reacting to fresh data.
    ui.timer(1.0, refresh_charts)


@ui.page("/settings")
def settings_page():
    page_header_title("Settings")
    ui.label("Add Cyclus").style(
        "font-size: 18px; font-weight: bold; margin-bottom: 10px;"
    )
    ui.input("Label").props("required")
    ui.input("IP").props("required")
    ui.button("Add Cyclus").style("margin-top: 10px;")


@ui.page("/athletes")
def athletes_page():
    page_header_title("Athletes")

    user_fields = [
        {"name": "first_name", "label": "First Name", "type": "text", "default": "New"},
        {"name": "last_name", "label": "Last Name", "type": "text", "default": "New"},
        {
            "name": "date_of_birth",
            "label": "Date of Birth",
            "type": "date",
            "default": "1990-01-01",
        },
        {"name": "gender", "label": "Gender", "type": "number", "default": 0},
        {
            "name": "body_weight_kg",
            "label": "Body Weight (kg)",
            "type": "number",
            "default": 0,
        },
        {
            "name": "body_height_m",
            "label": "Body Height (m)",
            "type": "number",
            "default": 0,
        },
        {
            "name": "drag_area_m2",
            "label": "Drag Area (m²)",
            "type": "number",
            "default": 0.33,
        },
        {
            "name": "drag_coefficient",
            "label": "Drag Coefficient",
            "type": "number",
            "default": 0.5,
        },
    ]

    create_api_table(api_url="http://api:8000/users", fields=user_fields)


@ui.page("/bikes")
def bikes_page():
    page_header_title("Bikes")
    user_fields = [
        {"name": "label", "label": "Label", "type": "text", "default": "New Bike"},
        {
            "name": "wheel_size_m",
            "label": "Wheel Size (m)",
            "type": "number",
            "default": 0.68,
        },
        {
            "name": "crank_length_m",
            "label": "Crank Length (m)",
            "type": "number",
            "default": 0,
        },
        {"name": "weight_kg", "label": "Weight (kg)", "type": "number", "default": 6.8},
        {
            "name": "chainring_size",
            "label": "Chainring Size",
            "type": "number",
            "default": 0,
        },
        {
            "name": "sprocket_size",
            "label": "Sprocket Size",
            "type": "number",
            "default": 12,
        },
    ]

    create_api_table(api_url="http://api:8000/bicycles", fields=user_fields)


@ui.page("/training_plans")
async def training_plans_page():
    current_plan = None
    page_header_title("Training Plans")

    def parse_interval_type(match):
        duration = match.group(1)
        power_start = match.group(3)
        unit_type = UNIT_TYPE_CODES[match.group(2) or "s"]

        # Group 4 is the optional end power. If missing, it's a flat interval!
        power_end = match.group(4) if match.group(4) else power_start

        # Groups 5 and 6 are the optional load marker and ID.
        load_type = LOAD_TYPE_CODES[match.group(5) or "W"]
        type_id = (
            match.group(6)
            if match.group(6)
            else ("1" if power_end != power_start else "0")
        )

        return (
            f"Interval({duration}, {power_start}, {power_end}, "
            f"{type_id}, {load_type}, {unit_type})"
        )

    def parse_workout_str(workout_str: str) -> WorkoutNode:
        if not workout_str:
            return Interval(0, 0, 0)  # Default to an empty workout
        allowed_names = {"Interval": Interval, "__builtins__": {}}
        workout_str = workout_str.replace("--", " -1")
        internal_str = re.sub(
            r"(\d+)([sSmMJj])?@(\d+)(?:-(\d+))?([WNI])?(?:_(\d+))?",
            parse_interval_type,
            workout_str,
        )
        return eval(internal_str, allowed_names)

    def flatten_to_data(flattened):
        time = 0
        data = [(0, 0)]
        for duration, start, end, type_id, _load_type, _unit_type in flattened:
            if type_id in [0, 1]:  # flat/ramp interval
                data.append((time, start))
                time += duration
                data.append((time, end))
            if type_id == 2:  # half wave interval
                for i in range(100):
                    t = time + (duration * i / 100)
                    p = start + (end - start) * (
                        0.5 - 0.5 * math.cos(math.pi * i / 100)
                    )
                    data.append((t, p))
                time += duration
                data.append((time, end))
            if type_id == 3:  # full wave interval
                for i in range(100):
                    t = time + (duration * i / 100)
                    p = start + (end - start) * 0.5 * (
                        1 - math.cos(2 * math.pi * i / 100)
                    )
                    data.append((t, p))
                time += duration
                data.append((time, start))
        return data

    def build_chart_options(workout: WorkoutNode) -> dict:
        data = flatten_to_data(workout.flatten())
        return {
            "legend": {
                "show": False,
            },
            "grid": {
                "left": 10,
                "right": 10,
                "top": 20,
                "bottom": 20,
                "containLabel": True,
            },
            "xAxis": {"type": "time"},
            "yAxis": {"type": "value"},
            "series": [
                {
                    "type": "line",
                    "name": "Power",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data,
                },
            ],
        }

    def update_chart():
        try:
            workout = parse_workout_str(workout_str.value)
            new_options = build_chart_options(workout)
            chart.options.update(new_options)
            chart.update()
        except Exception as e:
            ui.notify(f"Error parsing workout: {e}", color="negative")

    async def save_training_plan():
        global current_plan
        if current_plan is None:
            async with httpx2.AsyncClient() as client:
                res = await client.post(
                    "http://api:8000/training_plans",
                    json={
                        "label": label.value,
                        "plan": workout_str.value,
                        "duration_s": (
                            flatten_to_data(
                                parse_workout_str(workout_str.value).flatten()
                            )[-1][0]
                            if workout_str.value
                            else 0
                        ),
                    },
                )
                res.raise_for_status()
                current_plan = res.json().get("id")
                await write_training_plan_to_file()
                ui.notify("Training plan created!", color="positive")
        else:
            async with httpx2.AsyncClient() as client:
                res = await client.put(
                    f"http://api:8000/training_plans/{current_plan}",
                    json={
                        "label": label.value,
                        "plan": workout_str.value,
                        "duration_s": (
                            flatten_to_data(
                                parse_workout_str(workout_str.value).flatten()
                            )[-1][0]
                            if workout_str.value
                            else 0
                        ),
                    },
                )
                res.raise_for_status()
                await write_training_plan_to_file()
                ui.notify("Training plan updated!", color="info")
            await load_data()
            update_chart()

    async def write_training_plan_to_file():
        global current_plan
        workout = parse_workout_str(workout_str.value).flatten()
        with open(f"./training_plans/{current_plan}.stages", "w") as f:
            f.write(f"stage=0,0,0,0,0,{workout[0][4]},0\n")
            for duration, power_start, power_end, type_id, load_type, unit_type in workout:
                f.write(
                    f"stage=1,{duration},{power_start},{power_end},"
                    f"{type_id},{load_type},{unit_type}\n"
                )
            f.write(f"stage=3\n")
        ui.notify(f"Training plan written to ./training_plans/{current_plan}.stages")

    with ui.card().classes("w-full h-100 flex-1"):
        with ui.row().classes("w-full items-center"):
            label = ui.input(label="Label")
            workout_str = (
                ui.input(
                    label="Workout String",
                    placeholder="e.g. 3*(12*(30s@380W+30s@100W)+300s@150W)+600s@200W",
                )
                .classes("w-120")
                .on("keydown.enter", lambda e: update_chart())
            )
            ui.space()
            ui.button("Save", on_click=save_training_plan)
        chart = ui.echart(build_chart_options(Interval(0, 0, 0))).classes("w-full h-80")

    async def fetch_training_plans():
        async with httpx2.AsyncClient() as client:
            response = await client.get("http://api:8000/training_plans")
            return response.json()

    async def load_training_plan(plan_id):
        plans = await fetch_training_plans()
        plan = next((p for p in plans if p["id"] == plan_id), None)
        label.value = plan["label"]
        workout_str.value = plan["plan"]
        global current_plan
        current_plan = plan_id
        update_chart()

    async def fix_missing_obsolete_stages_files():
        plans = await fetch_training_plans()
        for plan in plans:
            stages_file_path = f"./training_plans/{plan['id']}.stages"
            if not os.path.exists(stages_file_path):
                workout = parse_workout_str(plan["plan"]).flatten()
                with open(stages_file_path, "w") as f:
                    f.write(f"stage=0,0,0,0,0,{workout[0][4]},0\n")
                    for duration, power_start, power_end, type_id, load_type, unit_type in workout:
                        f.write(
                            f"stage=1,{duration},{power_start},{power_end},{type_id},{load_type},{unit_type}\n"
                        )
                    f.write(f"stage=3\n")
                ui.notify(f"Created missing .stages file for plan ID {plan['id']}", color="positive")
        dir_list = os.listdir("./training_plans")
        for file_name in dir_list:
            if file_name.endswith(".stages"):
                plan_id = int(file_name.split(".")[0])
                if not any(plan["id"] == plan_id for plan in plans):
                    os.remove(f"./training_plans/{file_name}")
                    ui.notify(f"Removed obsolete .stages file for plan ID {plan_id}", color="negative")

    ui.button("Fix missing and obsolete .stages files", on_click=lambda: fix_missing_obsolete_stages_files())

    user_fields = [
        {"name": "id", "label": "ID", "type": "number", "editable": False},
        {"name": "label", "label": "Label", "type": "text", "default": "New Plan"},
        {
            "name": "plan",
            "label": "Plan",
            "type": "text",
            "editable": False,
        },
        {
            "name": "duration_s",
            "label": "Duration (s)",
            "type": "number",
            "default": 0,
            "editable": False,
        },
        {
            "name": "edit",
            "label": "",
            "type": "action",
            "align": "right",
            "handler": lambda e: load_training_plan(e.args),
        },
    ]

    table, load_data = create_api_table(
        api_url="http://api:8000/training_plans", fields=user_fields
    )
    
    ui.markdown("""
    # Workout String Format:
    Einfacher Intervall `300s@200W` (300 Sekunden...(s) bei 200 Watt...(W))
    
    Andere Kontrollvariablen:
    
    - Steigung(Inclination) `300s@5I` (300 Sekunden...(s) bei 5% Steigung)
    
    - Pedalkraft `300s@200N` (300 Sekunden...(s) bei 200 Newton)

    Wenn Einheit $\in\{$W,N,I$\}$ weggelassen dann wird Leistung...W angenommen.
    
    Andere Dauereinheiten:
    
    - Minuten `5S@200W` (5 Minuten...(M) bei 200 Watt...(W))
    
    - Meter `300m@200W` (300 Meter...(m) bei 200 Watt...(W))
    
    - Kilometer `3M@200W` (3 Kilometer...(M) bei 200 Watt...(W))
    
    - Joule `300j@200W` (300 Joule...(j) bei 200 Watt...(W))
    
    - Kilojoule `3J@200W` (3 Kilojoule...(J) bei 200 Watt...(W))

    Wenn Einheit $\in\{$s,S,m,M,j,J$\}$ weggelassen dann wird Leistung...W angenommen.

    Nichtkonstante Intervalformen:
    
    - Rampe `300s@100-300W_1`
    
    - Halbwelle `300s@100-300W_2`
    
    - Vollwelle `300s@100-300W_3`

    Wenn Intervallform nicht extra angegeben wird Rampe angenommen.

    Aneinanderreihung durch `+` z.B. `150s@100W+150s@300W`
    
    Wiederholungen durch `*` z.B. `3*(150s@100W+150s@300W)`
    
    Um letztes Intervall einer Wiederholung wegzulassen `--` z.B. 3*(150s@100W+150s@300W)-- sind 5 Intervalle jeweils 150s lang bei 100W,300W,100W,300W,100W
    """, extras=['latex']).style("width: 800px; margin: 10px auto 0;")


@ui.page("/training_sessions")
async def training_sessions_page():
    page_header_title("Training Sessions")

    async def fetch_training_sessions():
        async with httpx2.AsyncClient() as client:
            response = await client.get("http://api:8000/training_sessions")
            return response.json()

    async def read_training_session_from_file(session_id):
        data = {
            "time": [],
            "distance": [],
            "crank_rotations": [],
            "work": [],
            "cadence": [],
            "heart_rate": [],
            "speed": [],
            "transmission": [],
            "pedal_force": [],
            "power": [],
            "inclination": [],
            "work_per_heartbeat": [],
            "virtual_chainring": [],
            "virtual_sprocket": [],
        }
        with open(f"./training_sessions/{session_id}.data", "r") as f:
            for line in f:
                values = line[7:].strip().split(",")
                (
                    time,
                    distance,
                    crank_rotations,
                    work,
                    cadence,
                    heart_rate,
                    speed,
                    transmission,
                    pedal_force,
                    power,
                    inclination,
                    work_per_heartbeat,
                    virtual_chainring,
                    virtual_sprocket,
                ) = values
                data["time"].append(int(time))
                data["distance"].append(float(distance))
                data["crank_rotations"].append(float(crank_rotations))
                data["work"].append(float(work))
                data["cadence"].append(float(cadence))
                data["heart_rate"].append(float(heart_rate))
                data["speed"].append(float(speed))
                data["transmission"].append(float(transmission))
                data["pedal_force"].append(float(pedal_force))
                data["power"].append(float(power))
                data["inclination"].append(float(inclination))
                data["work_per_heartbeat"].append(float(work_per_heartbeat))
                data["virtual_chainring"].append(int(virtual_chainring))
                data["virtual_sprocket"].append(int(virtual_sprocket))
        return data

    legend_state = {
        "Distance": False,
        "Crank Rotations": False,
        "Work": False,
        "Cadence": True,
        "Heart Rate": True,
        "Speed": True,
        "Transmission": False,
        "Pedal Force": False,
        "Power": True,
        "Inclination": False,
    }

    async def build_chart_options(session_id: int) -> dict:
        data = (
            await read_training_session_from_file(session_id)
            if session_id
            else {
                "time": [],
                "distance": [],
                "crank_rotations": [],
                "work": [],
                "cadence": [],
                "heart_rate": [],
                "speed": [],
                "transmission": [],
                "pedal_force": [],
                "power": [],
                "inclination": [],
                "work_per_heartbeat": [],
                "virtual_chainring": [],
                "virtual_sprocket": [],
            }
        )
        data_distance = list(zip(data["time"], data["distance"]))
        data_crank_rotations = list(zip(data["time"], data["crank_rotations"]))
        data_work = list(zip(data["time"], data["work"]))
        data_cadence = list(zip(data["time"], data["cadence"]))
        data_heart_rate = list(zip(data["time"], data["heart_rate"]))
        data_speed = list(zip(data["time"], data["speed"]))
        data_transmission = list(zip(data["time"], data["transmission"]))
        data_pedal_force = list(zip(data["time"], data["pedal_force"]))
        data_power = list(zip(data["time"], data["power"]))
        data_inclination = list(zip(data["time"], data["inclination"]))
        return {
            "legend": {
                "bottom": -10,
                "left": 'center'
            },
            "grid": {
                "left": 10,
                "right": 10,
                "top": 10,
                "bottom": 50,
                "containLabel": True,
            },
            "xAxis": {"type": "time"},
            "yAxis": {"type": "value"},
            "legend": {
                "textStyle": {"color": "gray"},
                "selected": legend_state,
            },
            "series": [
                {
                    "type": "line",
                    "name": "Distance",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_distance,
                },
                {
                    "type": "line",
                    "name": "Crank Rotations",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_crank_rotations,
                },
                {
                    "type": "line",
                    "name": "Work",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_work,
                },
                {
                    "type": "line",
                    "name": "Cadence",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_cadence,
                },
                {
                    "type": "line",
                    "name": "Heart Rate",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_heart_rate,
                },
                {
                    "type": "line",
                    "name": "Speed",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_speed,
                },
                {
                    "type": "line",
                    "name": "Transmission",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_transmission,
                },
                {
                    "type": "line",
                    "name": "Pedal Force",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_pedal_force,
                },
                {
                    "type": "line",
                    "name": "Power",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_power,
                },
                {
                    "type": "line",
                    "name": "Inclination",
                    "symbol": "diamond",
                    "showSymbol": False,
                    "data": data_inclination,
                },
            ],
        }

    with ui.card().classes("w-full h-100 flex-1"):
        echart = ui.echart(await build_chart_options(session_id=None))

    async def view_session(session_id: int) -> None:
        ui.notify(f"Loading session {session_id}...")
        new_options = await build_chart_options(session_id)
        echart.options.update(new_options)
        echart.update()

    def on_legend_select_changed(e: events.GenericEventArguments) -> None:

        selected = e.args.get("selected")
        if not isinstance(selected, dict):
            return

        current = legend_state
        current.update(
            {str(name): bool(is_visible) for name, is_visible in selected.items()}
        )
        print(f"[legend] updated selection: {json.dumps(current, sort_keys=True)}")

    echart.on("chart:legendselectchanged", on_legend_select_changed)

    user_fields = [
        {"name": "id", "label": "ID", "type": "number", "editable": False},
        {"name": "user_id", "label": "User", "type": "number", "editable": False},
        {
            "name": "bicycle_id",
            "label": "Bicycle",
            "type": "number",
            "editable": False,
        },
        {
            "name": "training_plan_id",
            "label": "Training Plan",
            "type": "number",
            "editable": False,
        },
        {"name": "date", "label": "Date", "type": "date", "editable": False},
        {
            "name": "duration_s",
            "label": "Duration (s)",
            "type": "number",
            "editable": False,
        },
        {
            "name": "distance_km",
            "label": "Distance (km)",
            "type": "number",
            "editable": False,
        },
        {
            "name": "fit_file_path",
            "label": "FIT File",
            "type": "string",
            "editable": False,
        },
        {
            "name": "view",
            "label": "",
            "type": "action",
            "align": "right",
            "handler": lambda e: view_session(e.args),
        },
        {
            "name": "download",
            "label": "",
            "type": "action",
            "align": "right",
            "handler": lambda e: ui.download(
                f"/training_sessions/{e.args}/download"
            ),
        },
    ]

    create_api_table(api_url="http://api:8000/training_sessions", fields=user_fields)


ui.run(favicon="🚲")
