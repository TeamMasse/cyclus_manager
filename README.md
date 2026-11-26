In .env die IP-Adressen anpassen und docker compose up -d

# database upgrade
docker run --name pgauto -it \
	--mount type=bind,source=./pgdata,target=/var/lib/postgresql/data \
	-e POSTGRES_PASSWORD=password \
	-e PGAUTO_ONESHOT=yes \
	pgautoupgrade/pgautoupgrade:latest

# dateien löschen
c2d/261126_1255 TF Interface.c2d
