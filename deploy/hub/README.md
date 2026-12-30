# Team hub deploy (Dokploy on biriyani)

The hub runs as a container behind Traefik at `https://ctf-hub.deepanalve.dev`.
It does two jobs:

- **Shared board** (`/team/*`): friends' runners claim challenges so no two
  machines solve the same one.
- **Shared dashboard** (`/`): every runner streams its agents' traces here, so
  one page shows all machines' agents live. It is gated by the team token:
  open `https://ctf-hub.deepanalve.dev/?token=<CTF_TEAM_TOKEN>` once and the
  token is kept in a cookie.

## Build and deploy

1. Build the image on the host, from the repo root so the backend paths resolve:
   `sudo docker build -t ctf-hub:local -f deploy/hub/Dockerfile .`
   The image carries only the light modules (`hub`, `fleet`, `models`, `tracing`)
   and `dashboard_static/`; `models.py` lazy-imports the heavy ML stack, which the
   hub never runs, so the image stays small.
2. Dokploy app: project `ctf-hub`, a docker-compose service using this compose,
   with `CTF_TEAM_TOKEN` set in the app's Environment (the shared team secret).
3. Redeploy from Dokploy (`compose.redeploy`) after a new image build.

## Friends join

    ctf-team --hub https://ctf-hub.deepanalve.dev --name <machine>

with the same `CTF_TEAM_TOKEN` in their environment. Their runner claims work and
streams its agents to the hub. To watch everyone, open the dashboard URL above.

Everything lives in the `board` volume at `/data` (board state, streamed traces,
`logs/board.json`), so it all survives a restart.
