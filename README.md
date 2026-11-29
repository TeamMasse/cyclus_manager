In .env die IP-Adressen anpassen und docker compose up -d

# Database upgrade
docker run --name pgauto -it \
	--mount type=bind,source=./pgdata,target=/var/lib/postgresql/data \
	-e POSTGRES_PASSWORD=password \
	-e PGAUTO_ONESHOT=yes \
	pgautoupgrade/pgautoupgrade:latest

# Dateien löschen
c2d/261126_1255 TF Interface.c2d

# Workout String Format:
Einfacher Intervall `300s@200W` (300 Sekunden...(s) bei 200 Watt...(W))
Andere Kontrollvariablen:
- Steigung(Inclination) `300s@5I` (300 Sekunden...(s) bei 5% Steigung)
- Pedalkraft `300s@200N` (300 Sekunden...(s) bei 200 Newton)

Wenn Einheit $\in\{\text{W,N,I}\}$ weggelassen dann wird Leistung...W angenommen.

Andere Dauereinheiten:
- Minuten `5S@200W` (5 Minuten...(M) bei 200 Watt...(W))
- Meter `300m@200W` (300 Meter...(m) bei 200 Watt...(W))
- Kilometer `3M@200W` (3 Kilometer...(M) bei 200 Watt...(W))
- Joule `300j@200W` (300 Joule...(j) bei 200 Watt...(W))
- Kilojoule `3J@200W` (3 Kilojoule...(J) bei 200 Watt...(W))

Wenn Einheit $\in\{\text{s,S,m,M,j,J}\}$ weggelassen dann wird Leistung...W angenommen.

Nichtkonstante Intervalformen:
- Rampe `300s@100-300W_1`
- Halbwelle `300s@100-300W_2`
- Vollwelle `300s@100-300W_3`

Wenn Intervallform nicht extra angegeben wird Rampe angenommen.

Aneinanderreihung durch `+` z.B. `150s@100W+150s@300W`
Wiederholungen durch `*` z.B. `3*(150s@100W+150s@300W)`
Um letztes Intervall einer Wiederholung wegzulassen `--` z.B. 3*(150s@100W+150s@300W)-- sind 5 Intervalle jeweils 150s lang bei 100W,300W,100W,300W,100W
