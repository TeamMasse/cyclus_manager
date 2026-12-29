import os
import gzip
from datetime import datetime, timedelta
import psycopg
from psycopg import sql
from contextlib import asynccontextmanager
import asyncio
import json
import uuid
import redis.asyncio as redis
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from fit_tool import FitFileBuilder
from fit_tool.profile.messages.event_message import EventMessage
from fit_tool.profile.messages.session_message import SessionMessage
from fit_tool.profile.messages.file_id_message import FileIdMessage
from fit_tool.profile.messages.record_message import RecordMessage
from fit_tool.profile.profile_type import FileType, Manufacturer, Event, EventType, Sport
from io import BytesIO
import pandas as pd
from lxml import etree

WATCH_DIR = "/api/data/c2d"
FIT_OUTPUT_DIR = "/api/data/fit"

# Global Redis client
redis_client = None
ENV_DATABASE_URL = os.getenv("DATABASE_URL")

class ErgometerFileHandler(FileSystemEventHandler):
    def __init__(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue):
        self.loop = loop
        self.queue = queue

    def _enqueue_if_valid(self, path_str: str):
        path = Path(path_str)
        # Ignore the output /data/fit directory, temp lftp files, and non-XML files
        if FIT_OUTPUT_DIR in str(path) or path.name.startswith("."):
            return
        if path.suffix.lower() in {".c2d"}:  # adjust extension if needed
            self.loop.call_soon_threadsafe(self.queue.put_nowait, str(path))

    def on_closed(self, event):
        # Fires on Linux once lftp finishes writing and closes the file
        if not event.is_directory:
            self._enqueue_if_valid(event.src_path)

    def on_moved(self, event):
        # lftp often downloads to a temp file and renames it upon completion
        if not event.is_directory:
            self._enqueue_if_valid(event.dest_path)
            
def parse_proprietary_xml(xml_path: str) -> tuple[dict, list[dict]]:
    print(f"Parsing XML: {xml_path}")
    with open(xml_path, 'rb') as f:
        raw = f.read()
    print(f"Read {len(raw)} bytes from {xml_path}")
    print(f"First 200 bytes: {raw[:200]}")
    b=raw
    print(f"First 200 bytes: {b[:20]}")
    b = b[3:]
    try:
        s = b.decode('utf-8')
    except Exception:
        s = b.decode('utf-8', errors='replace')
    print(f"Decoded string length: {len(s)}")
    print(f"first 200 chars: {s[:200]}")
    
    # Try lxml with recover if available
    print("Using lxml for XML parsing")
    parser = etree.XMLParser(recover=True)
    root = etree.fromstring(s.encode('utf-8'), parser=parser)
    # except Exception:
    #     # fallback: return decoded string
        
    #     print("Failed to parse XML with lxml, returning raw string")
    #     root = None
    print(parser.error_log)
    
    print("Parsed XML with lxml")
    print(" ")
    print("Root tag:", root.tag)
    print("Root attributes:", root.attrib)
    
    # The XML document has ``body`` as its root element, with athlete nested
    # under ``body/C2D/System``.
    athlete = root.find("C2D/System/Athlete")
    '''<Athlete id="0">
      <Firstname>Michael</Firstname>
      <Name>W</Name>
      <Sex>1</Sex>
      <DoB>2/23/1988 12:00:00 AM</DoB>
      <Area>0.44</Area>
      <Weight>72.00005</Weight>
      <Height>1.819998</Height>
      <Cw>0.715</Cw>'''
    with psycopg.connect(ENV_DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE first_name = %s and last_name = %s and date_of_birth = %s and gender = %s and body_weight_kg = %s and body_height_m = %s and drag_area_m2 = %s and drag_coefficient = %s;", (athlete.find("Firstname").text, athlete.find("Name").text, athlete.find("DoB").text, athlete.find("Sex").text, athlete.find("Weight").text, athlete.find("Height").text, athlete.find("Area").text, athlete.find("Cw").text))
                rows = cur.fetchall()
    athlete_id = rows[0][0] if rows else None
    bicycle = root.find("C2D/System/CycleData")
    '''<CycleData id="0">
      <crank>0.1725</crank>
      <perim>2.113</perim>
      <weight>8</weight>
      <front>53</front>
      <rear>13</rear>
      <fix>True</fix>
    </CycleData>'''
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
                    cur.execute("SELECT id FROM bicycles WHERE crank_length_m = %s AND weight_kg = %s AND chainring_size = %s AND sprocket_size = %s;", (bicycle.find("crank").text, bicycle.find("weight").text, bicycle.find("front").text, bicycle.find("rear").text))
                    rows = cur.fetchall()
    bicycle_id = rows[0][0] if rows else None
    training = root.find("C2D/Training")
    '''<Training>
    <Date>11/12/2007 4:04:03 PM</Date>
    <Data>StageIndex;idTime;idDistance;idRevolutions;idWork;idCadence;idHeartrate;idSpeed;idTransmission;idPedalForce;idPower;idInclination;idWorkPerBeat
0;0;0;0;0;70.0;132;36.2;8.61;49;62;-2.05;28
0;130;0;0;10;71.0;132;36.6;8.61;49;63;-2.09;29
0;250;0;0;20;71.0;132;36.9;8.61;65;84</Data></Training>'''
    Data_text = training.find("Data").text
    data = pd.read_csv(BytesIO(Data_text.encode('utf-8')), sep=';', header=0)
    header = {
        "user_id": athlete_id,
        "bicycle_id": bicycle_id,
        "start_timestamp": datetime.strptime(training.find("Date").text, "%m/%d/%Y %I:%M:%S %p"),
        "training_plan_id": None,  # TODO This would need to be determined based on your logic
        "duration_s": int(data["idTime"].iloc[-1]/1000),
        "distance_m": float(data["idDistance"].iloc[-1]),
        "fit_file_path": str(Path(xml_path).with_suffix(".fit").relative_to(WATCH_DIR)),
    }
    samples = []
    for _, row in data.iterrows():
        sample = {
            "timestamp": header["start_timestamp"] + timedelta(milliseconds=row["idTime"]),
            "distance_m": float(row["idDistance"]),
            "cadence_rpm": float(row["idCadence"]),
            "heart_rate_bpm": float(row["idHeartrate"]),
            "speed_kmh": float(row["idSpeed"]),
            "pedal_force_n": float(row["idPedalForce"]),
            "power_w": float(row["idPower"]),
            "inclination_percent": float(row["idInclination"]),
        }
        samples.append(sample)

    return header, samples
    
def convert_xml_to_fit(xml_path: str, output_fit_path: str) -> dict:
    # parse_proprietary_xml() is your XML extraction logic
    header, samples = parse_proprietary_xml(xml_path) 

    builder = FitFileBuilder(auto_define=True, min_string_size=50)

    # 1. File ID Header
    file_id = FileIdMessage()
    file_id.type = FileType.ACTIVITY
    file_id.manufacturer = Manufacturer.DEVELOPMENT
    file_id.time_created = int(header["start_timestamp"].timestamp() * 1000)
    builder.add(file_id)
    
    message = EventMessage()
    message.event = Event.TIMER
    message.event_type = EventType.START
    message.timestamp = int(header["start_timestamp"].timestamp() * 1000)
    builder.add(message)

    records = []
    for sample in samples:
        record = RecordMessage()
        record.timestamp = sample["timestamp"].timestamp() * 1000  # convert to milliseconds
        record.distance = sample["distance_m"]
        record.cadence = sample["cadence_rpm"]
        record.heart_rate = sample["heart_rate_bpm"]
        record.speed = sample["speed_kmh"] / 3.6  # convert km/h to m/s
        record.power = sample["power_w"]
        record.grade = sample["inclination_percent"]
        records.append(record)
    
    builder.add_all(records)
    
    message = EventMessage()
    message.event = Event.TIMER
    message.event_type = EventType.STOP
    message.timestamp = samples[-1]["timestamp"].timestamp() * 1000  # convert to milliseconds
    builder.add(message)

    fit_file = builder.build()
    os.makedirs(os.path.dirname(output_fit_path), exist_ok=True)
    fit_file.to_file(output_fit_path)

    return header

async def process_queue(queue: asyncio.Queue):
    while True:
        xml_path = await queue.get()
        try:
            fit_path = xml_path.replace(WATCH_DIR, FIT_OUTPUT_DIR, 1)
            fit_path = str(Path(fit_path).with_suffix(".fit"))

            # 1. Convert XML -> .fit
            session = await asyncio.to_thread(convert_xml_to_fit, xml_path, fit_path)
            # 2. Upsert into Postgres 'sessions' table
            await asyncio.to_thread(create_training_session, session)
            print(f"[Parser] Processed {xml_path} -> {fit_path}")
        except Exception as e:
            print(f"[Parser] Failed to process {xml_path}: {e}")
        finally:
            queue.task_done()

@asynccontextmanager
async def lifespan(app: FastAPI):
    global redis_client
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    redis_client = redis.from_url(redis_url)
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()

    # Optional: catch any files synced while the api container was down
    for existing in Path(WATCH_DIR).rglob("*"):
        if existing.is_file() and FIT_OUTPUT_DIR not in str(existing) and existing.suffix.lower() in {".c2d"}:
            expected_fit = Path(str(existing).replace(WATCH_DIR, FIT_OUTPUT_DIR, 1)).with_suffix(".fit")
            if not expected_fit.exists():
                queue.put_nowait(str(existing))

    observer = Observer()
    observer.schedule(ErgometerFileHandler(loop, queue), WATCH_DIR, recursive=True)
    observer.start()

    worker_task = asyncio.create_task(process_queue(queue))
    yield
    await redis_client.close()
    observer.stop()
    observer.join()
    worker_task.cancel()

app = FastAPI(lifespan=lifespan)

class CommandRequest(BaseModel):
    command: str
    
class LoadPlanRequest(BaseModel):
    plan_id: int

@app.post("/api/ergometers/{label}/command")
async def send_ergometer_command(label: str, req: CommandRequest):
    req_id = str(uuid.uuid4()) # Create a unique ID for this HTTP request
    
    # 1. Subscribe to the response channel BEFORE sending the command
    pubsub = redis_client.pubsub()
    await pubsub.subscribe(f"ergo/responses/{label}")
    
    # 2. Publish the command to the Device Manager
    payload = {"label": label, "command": req.command, "req_id": req_id}
    await redis_client.publish("ergo/commands", json.dumps(payload))
    
    # 3. Wait for the specific response to come back
    async def wait_for_response():
        async for message in pubsub.listen():
            if message['type'] == 'message':
                data = json.loads(message['data'])
                # Ensure this response belongs to THIS http request
                if data.get('req_id') == req_id:
                    return data
    try:
        # Timeout after 5.5 seconds
        result = await asyncio.wait_for(wait_for_response(), timeout=5.5)
        await pubsub.unsubscribe()
        
        if "error" in result:
            raise HTTPException(status_code=500, detail=result["error"])
            
        return {"status": "success", "response": result.get("response")}
        
    except asyncio.TimeoutError:
        await pubsub.unsubscribe()
        raise HTTPException(status_code=504, detail="Timeout waiting for Device Manager")

@app.post("/api/ergometers/{label}/time")
async def set_ergometer_time(label: str):
    response = await send_ergometer_command(label, CommandRequest(command="time=" + datetime.now().strftime("%d.%m.%Y %H:%M:%S")))
    return response

@app.post("/api/ergometers/{label}/setup")
async def setup_cyclus(label: str, user_id: int, bicycle_id: int):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM users WHERE id = %s;", (user_id,))
            user = cur.fetchone()
            response1 = await send_ergometer_command(label, CommandRequest(command=f"user1=0,{user[1]},{user[2]},{datetime.strftime(user[3], '%d.%m.%Y')},{user[4]},{user[5]},{user[6]},{user[7]},{user[8]}"))
            #print(f"Fetched user: {user}") #Fetched user: (1, 'Theo', 'Fischer', datetime.date(2006, 6, 13), 1, 95.0, 1.92, 0.5, 0.3)
            
            cur.execute("SELECT * FROM bicycles WHERE id = %s;", (bicycle_id,))
            bicycle = cur.fetchone()
            response2 = await send_ergometer_command(label, CommandRequest(command=f"cycle1=0,{bicycle[2]},{bicycle[3]},{bicycle[4]},{bicycle[5]},{bicycle[6]},{bicycle[5]},{bicycle[6]}"))
            #print(f"Fetched bicycle: {bicycle}") #Fetched bicycle: (1, 'FES', 0.68, 0.17, 6.8, 57, 12)
            
    return {"id": label, "user_response": response1, "bicycle_response": response2}

@app.post("/api/ergometers/{label}/load_plan")
async def load_training_plan(label: str, req: LoadPlanRequest):
    req_id = str(uuid.uuid4()) # Create a unique ID for this HTTP request
    
    # 1. Subscribe to the response channel BEFORE sending the command
    pubsub = redis_client.pubsub()
    await pubsub.subscribe(f"ergo/responses/{label}")
    
    # 2. Publish the command to the Device Manager
    payload = {"label": label, "plan_id": req.plan_id, "req_id": req_id}
    await redis_client.publish("ergo/load_plan", json.dumps(payload))
    
    # 3. Wait for the specific response to come back
    async def wait_for_response():
        async for message in pubsub.listen():
            if message['type'] == 'message':
                data = json.loads(message['data'])
                # Ensure this response belongs to THIS http request
                if data.get('req_id') == req_id:
                    return data
    try:
        # Timeout after 5.5 seconds
        result = await asyncio.wait_for(wait_for_response(), timeout=5.5)
        await pubsub.unsubscribe()
        
        if "error" in result:
            raise HTTPException(status_code=500, detail=result["error"])
            
        return {"status": "success", "response": result.get("response")}
        
    except asyncio.TimeoutError:
        await pubsub.unsubscribe()
        raise HTTPException(status_code=504, detail="Timeout waiting for Device Manager")

@app.get("/health")
def health():
    return {"status": "healthy"}

@app.get("/health/db")
def db_health():
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1;")
            return {"db_ok": cur.fetchone()[0] == 1}

@app.get("/users")
def list_users():
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM users;")
            rows = cur.fetchall()
    return [{"id": row[0], "first_name": row[1], "last_name": row[2], "date_of_birth": row[3], "gender": row[4], "body_weight_kg": row[5], "body_height_m": row[6], "drag_area_m2": row[7], "drag_coefficient": row[8]} for row in rows]


def insert_with_sequence_recovery(conn, cur, table_name, query, values):
    try:
        with conn.transaction():
            cur.execute(query, values)
    except psycopg.errors.UniqueViolation as exc:
        if exc.diag.constraint_name != f"{table_name}_pkey":
            raise

        cur.execute(
            sql.SQL("LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE;").format(
                sql.Identifier(table_name)
            )
        )
        cur.execute(
            sql.SQL(
                """
                SELECT setval(
                    pg_get_serial_sequence(%s, 'id'),
                    COALESCE(MAX(id), 1),
                    MAX(id) IS NOT NULL
                )
                FROM {};
                """
            ).format(sql.Identifier(table_name)),
            (table_name,),
        )
        cur.execute(query, values)
    return cur.fetchone()[0]


@app.post("/users")
def create_user(user: dict):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            user_id = insert_with_sequence_recovery(
                conn,
                cur,
                "users",
                '''
                INSERT INTO users
                ("first_name", "last_name", "date_of_birth", "gender", "body_weight_kg", "body_height_m", "drag_area_m2", "drag_coefficient")
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING "id";
                ''',
                (
                    user["first_name"],
                    user["last_name"],
                    user["date_of_birth"],
                    user["gender"],
                    user["body_weight_kg"],
                    user["body_height_m"],
                    user["drag_area_m2"],
                    user["drag_coefficient"],
                ),
            )
            conn.commit()
    return {"id": user_id, **user}

@app.put("/users/{user_id}")
def update_user(user_id: int, user: dict):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                '''
                UPDATE users
                SET "first_name" = %s, "last_name" = %s, "date_of_birth" = %s, "gender" = %s, "body_weight_kg" = %s, "body_height_m" = %s, "drag_area_m2" = %s, "drag_coefficient" = %s
                WHERE "id" = %s;
                ''',
                (
                    user["first_name"],
                    user["last_name"],
                    user["date_of_birth"],
                    user["gender"],
                    user["body_weight_kg"],
                    user["body_height_m"],
                    user["drag_area_m2"],
                    user["drag_coefficient"],
                    user_id,
                ),
            )
            conn.commit()
    return {"id": user_id, **user}

@app.delete("/users/{user_id}")
def delete_user(user_id: int):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM users WHERE id = %s;", (user_id,))
            conn.commit()
    return {"status": "deleted", "id": user_id}

@app.get("/bicycles")
def list_bicycles():
    try:
        with psycopg.connect(ENV_DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM bicycles;")
                rows = cur.fetchall()
        return [{"id": row[0], "label": row[1], "wheel_size_m": row[2], "crank_length_m": row[3], "weight_kg": row[4], "chainring_size": row[5], "sprocket_size": row[6]} for row in rows]
    except psycopg.Error as error:
        print(f"Database error while fetching bicycles: {error!r}", flush=True)
        raise HTTPException(
            status_code=500,
            detail="Database error while fetching bicycles",
        ) from None

@app.post("/bicycles")
def create_bicycle(bicycle: dict):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            bicycle_id = insert_with_sequence_recovery(
                conn,
                cur,
                "bicycles",
                '''
                INSERT INTO bicycles
                ("label", "wheel_size_m", "crank_length_m", "weight_kg", "chainring_size", "sprocket_size")
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING "id";
                ''',
                (
                    bicycle["label"],
                    bicycle["wheel_size_m"],
                    bicycle["crank_length_m"],
                    bicycle["weight_kg"],
                    bicycle["chainring_size"],
                    bicycle["sprocket_size"],
                ),
            )
            conn.commit()
    return {"id": bicycle_id, **bicycle}

@app.put("/bicycles/{bicycle_id}")
def update_bicycle(bicycle_id: int, bicycle: dict):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                '''
                UPDATE bicycles
                SET "label" = %s, "wheel_size_m" = %s, "crank_length_m" = %s, "weight_kg" = %s, "chainring_size" = %s, "sprocket_size" = %s
                WHERE "id" = %s;
                ''',
                (
                    bicycle["label"],
                    bicycle["wheel_size_m"],
                    bicycle["crank_length_m"],
                    bicycle["weight_kg"],
                    bicycle["chainring_size"],
                    bicycle["sprocket_size"],
                    bicycle_id,
                ),
            )
            conn.commit()
    return {"id": bicycle_id, **bicycle}

@app.delete("/bicycles/{bicycle_id}")
def delete_bicycle(bicycle_id: int):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM bicycles WHERE id = %s;", (bicycle_id,))
            conn.commit()
    return {"status": "deleted", "id": bicycle_id}

@app.get("/training_plans")
def list_training_plans():
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM training_plans;")
            rows = cur.fetchall()
    return [{"id": row[0], "label": row[1], "plan": row[2], "duration_s": row[3]} for row in rows]

@app.post("/training_plans")
def create_training_plan(plan: dict):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            plan_id = insert_with_sequence_recovery(
                conn,
                cur,
                "training_plans",
                '''
                INSERT INTO training_plans
                ("label", "plan", "duration_s")
                VALUES (%s, %s, %s)
                RETURNING "id";
                ''',
                (
                    plan["label"],
                    plan["plan"],
                    plan["duration_s"],
                ),
            )
            conn.commit()
    return {"id": plan_id, **plan}

@app.put("/training_plans/{plan_id}")
def update_training_plan(plan_id: int, plan: dict):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                '''
                UPDATE training_plans
                SET "label" = %s, "plan" = %s, "duration_s" = %s
                WHERE "id" = %s;
                ''',
                (
                    plan["label"],
                    plan["plan"],
                    plan["duration_s"],
                    plan_id,
                ),
            )
            conn.commit()
    return {"id": plan_id, **plan}

@app.delete("/training_plans/{plan_id}")
def delete_training_plan(plan_id: int):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM training_plans WHERE id = %s;", (plan_id,))
            conn.commit()
    os.remove(f"./training_plans/{plan_id}.stages")
    return {"status": "deleted", "id": plan_id}

@app.get("/training_sessions")
def list_training_sessions():
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM training_sessions;")
            rows = cur.fetchall()
            for i in range(len(rows)):
                rows[i] = list(rows[i])
                if rows[i][1] is not None:
                    cur.execute("SELECT first_name, last_name FROM users WHERE id = %s;", (rows[i][1],))
                    user_row = cur.fetchone()
                    if user_row:
                        rows[i][1] = f"{user_row[0]} {user_row[1]}"
                if rows[i][2] is not None:
                    cur.execute("SELECT label FROM bicycles WHERE id = %s;", (rows[i][2],))
                    bicycle_row = cur.fetchone()
                    if bicycle_row:
                        rows[i][2] = bicycle_row[0]
                if rows[i][3] is not None:
                    cur.execute("SELECT label FROM training_plans WHERE id = %s;", (rows[i][3],))
                    plan_row = cur.fetchone()
                    if plan_row:
                        rows[i][3] = plan_row[0]
    return [{"id": row[0], "user_id": row[1], "bicycle_id": row[2], "training_plan_id": row[3], "date": row[4], "duration_s": row[5], "distance_km": row[6], "fit_file_path": row[7]} for row in rows]

@app.get("/training_sessions/{session_id}/download")
def download_training_session(session_id: int):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT fit_file_path FROM training_sessions WHERE id = %s;", (session_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Training session not found")
            file_path = Path(FIT_OUTPUT_DIR) / row[0]
            if not file_path.exists():
                raise HTTPException(status_code=404, detail="FIT file not found")
            filename = file_path.name
    return FileResponse(
        path=file_path,
        filename=filename,  # Sets Content-Disposition header
        media_type="application/octet-stream"  # Force download instead of display
    )

@app.post("/training_sessions")
def create_training_session(session: dict):
    with psycopg.connect(ENV_DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                '''
                INSERT INTO training_sessions
                ("user_id", "bicycle_id", "training_plan_id", "date", "duration_s", "distance_km", "fit_file_path")
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING "id";
                ''',
                (
                    session["user_id"],
                    session["bicycle_id"],
                    session["training_plan_id"],
                    session["start_timestamp"],
                    session["duration_s"],
                    session["distance_m"]/1000.0,
                    session["fit_file_path"]
                ),
            )
            session_id = cur.fetchone()[0]
            conn.commit()
    return {"id": session_id, **session}

