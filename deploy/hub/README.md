# Team hub deploy (Dokploy on biriyani)

The hub (`backend/hub.py`, copied here as `hub.py` at build time) runs as a
container behind Traefik at `https://ctf-hub.deepanalve.dev`.

1. Build the image on the host: `sudo docker build -t ctf-hub:local -f Dockerfile .`
   (with `hub.py` beside this Dockerfile).
2. Dokploy app: project `ctf-hub`, a docker-compose service using this compose,
   with `CTF_TEAM_TOKEN` set in the app's Environment (the shared team secret).
3. Friends join with: `ctf-team --hub https://ctf-hub.deepanalve.dev --name <machine>`
   and the same `CTF_TEAM_TOKEN`.

The board lives in the `board` volume, so claims and solves survive a restart.
