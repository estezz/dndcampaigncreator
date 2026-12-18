### DND Campaign Creator ###
This is an open source project to create DnD Canpaigns using AI. I takes input about the campaign you want and generates a campaing for a DM to use. It creates the monsters, NPCs, maps, images, and a story.

## How To Run this.

## Deploying to `cave`

Run the local deployment pipeline script to test, build the Docker image, stream it over SSH to `cave`, sync `dnd.service` when changed, restart systemd, and verify the app responds on port `8000`:

```bash
./deploy.sh
```

### Prerequisites on `cave`
- SSH access configured for `leo@cave` (override with `--user` / `--host`)
- Docker and systemd installed on `cave`
- Runtime secrets file present at `/opt/dndcampaigncreator/.env`
- Persistent user data (accounts, campaigns, play sessions, generated images) and logs are bind-mounted under `/opt/dndcampaigncreator/saved_campaigns` and `/opt/dndcampaigncreator/logs`

### Common Options
- Preview steps without making changes: `./deploy.sh --dry-run`
- Skip local unit tests: `./deploy.sh --skip-tests`
- Roll back `cave` to the previous deployed image: `./deploy.sh --rollback`
- See all flags and environment overrides: `./deploy.sh --help`


