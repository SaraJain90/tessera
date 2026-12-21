# Deploying Tessera

One Oracle Cloud VM runs Postgres, the API, the worker and Caddy (HTTPS). Vercel runs the website
and forwards `/api/*` to the VM, so the browser only ever talks to the Vercel address.

```
browser -> https://YOUR-APP.vercel.app -> /api/* -> https://API_HOST (Caddy) -> api:8000 -> postgres
```

## 1. Create the VM

1. Sign up at cloud.oracle.com (Always Free). Pick your home region carefully: it can't change.
2. Compute, Instances, Create instance.
   - Image: Canonical Ubuntu 24.04.
   - Shape: Ampere `VM.Standard.A1.Flex`, 4 OCPUs and 24 GB memory (all free). The embedding model
     needs about 1.5 GB of memory, so the tiny AMD shape won't do.
   - Download the private SSH key Oracle offers. You can't get it again.
3. "Out of capacity" is common. Try another availability domain, or try again later.
4. Note the instance's public IP, for example `140.238.10.20`.

## 2. Open ports 80 and 443

Oracle blocks them in two places.

1. Networking, Virtual cloud networks, your VCN, Security lists, Default. Add two ingress rules:
   source `0.0.0.0/0`, TCP, destination ports `80` and `443`.
2. On the VM itself (after step 3's SSH):

   ```
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
   sudo netfilter-persistent save
   ```

## 3. Install Docker and get the code

From your laptop (Ubuntu terminal), with the key you downloaded:

```
chmod 600 ~/oracle.key
ssh -i ~/oracle.key ubuntu@140.238.10.20
```

On the VM:

```
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu
exit
```

SSH in again so the group applies, then clone. While the repo is private, GitHub asks for a
password: use a personal access token (GitHub, Settings, Developer settings, fine-grained token,
read access to this repo).

```
git clone https://github.com/YOUR-USER/tessera.git
cd tessera
```

## 4. Secrets

```
cp deploy.env.example deploy.env
cp backend/.env.prod.example backend/.env.prod
openssl rand -hex 24   # run twice, one for each password
nano deploy.env
nano backend/.env.prod
```

- `API_HOST`: the IP with dashes plus `.sslip.io`, for example `140-238-10-20.sslip.io`. sslip.io
  points that name at the IP, so Caddy can get a real certificate without buying a domain.
- `backend/.env.prod`: the same sign-in client and Groq values as your local `backend/.env`.
  Leave the redirect URI as it is until step 7.

## 5. Start everything

```
docker compose -f docker-compose.prod.yml --env-file deploy.env up -d --build
```

The first start builds the image and downloads the models, so give it a few minutes. Then replace
the development password the migrations gave the API role:

```
source deploy.env
docker compose -f docker-compose.prod.yml --env-file deploy.env exec postgres \
  psql -U tessera -c "ALTER ROLE tessera_app PASSWORD '$APP_DB_PASSWORD'"
docker compose -f docker-compose.prod.yml --env-file deploy.env restart api
```

Check from your laptop: `curl https://140-238-10-20.sslip.io/health` should print `{"status":"ok"}`.

## 6. Load the demo community

Embedding 795 documents takes about an hour. It runs in the background, so you can log out.

```
docker compose -f docker-compose.prod.yml --env-file deploy.env run -d --name demo-load \
  worker python -m tessera.dev.demo_community
docker logs -f demo-load   # Ctrl+C stops watching, not the load
```

It's done when the log says `saved 795 docs`. Then let your Google account sign in:

```
docker compose -f docker-compose.prod.yml --env-file deploy.env run --rm \
  worker python -m tessera.dev.demo_member you@gmail.com
```

## 7. Website on Vercel

1. vercel.com, sign in with GitHub, Add New, Project, import the tessera repo.
2. Root directory: `web`. Environment variable `TESSERA_API_URL` = `https://140-238-10-20.sslip.io`.
3. Deploy, and note the address, for example `https://tessera-sara.vercel.app`.
4. Google Cloud console, your sign-in OAuth client: add the redirect URI
   `https://tessera-sara.vercel.app/api/auth/google/callback`.
5. On the VM, put that same URI in `backend/.env.prod` as `TESSERA_SIGNIN_REDIRECT_URI`, then
   `docker compose -f docker-compose.prod.yml --env-file deploy.env up -d api`.

While the Google consent screen is in testing mode, only the test users listed there can sign in.

## 8. Nightly backups

```
crontab -e
```

Add this line (02:30 server time, keeps 7 days in `~/backups`):

```
30 2 * * * /home/ubuntu/tessera/infra/backup.sh >> /home/ubuntu/backup.log 2>&1
```

## 9. Automatic sync of Drive and Notion

The worker keeps the Udaan community up to date by itself: every hour, and when an admin presses
**Sync now** (docs/decisions/0013). It needs the logins once.

On the server:

```
cp backend/.env.sync.example backend/.env.sync
docker compose -f docker-compose.prod.yml --env-file deploy.env run --rm worker \
  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
nano backend/.env.sync
```

Paste the printed key as `TESSERA_SECRETS_KEY`, and keep a copy somewhere safe. Copy the Google
and Notion lines from your laptop's `backend/.env`. Then apply the migration and restart:

```
docker compose -f docker-compose.prod.yml --env-file deploy.env exec -T postgres \
  psql -U tessera -d tessera -v ON_ERROR_STOP=1 -f /docker-entrypoint-initdb.d/007_sync.sql
docker compose -f docker-compose.prod.yml --env-file deploy.env up -d --build api worker
docker logs -f tessera-worker-1
```

The log says `worker started, syncing google, notion every 60 minutes`, then runs the first sync.

From now on the server owns the Notion logins. Don't run `make crawl-notion` from the laptop
against the live database: Notion swaps the login on each use, and the two copies would lock each
other out.

**When a login expires** (the admin page shows it in red): log in again on the laptop
(`make google-login` or `make notion-login`), copy the new line into `backend/.env.sync`, then
save just that login and press **Sync now**:

```
docker compose -f docker-compose.prod.yml --env-file deploy.env up -d worker
docker compose -f docker-compose.prod.yml --env-file deploy.env exec worker \
  python -m tessera.dev.save_login google
```

Use `notion-install` for the Notion install, or `notion-member rehaan@gmail.com` for one member.
Only that login changes; the others keep the copies the worker has been rotating.

## Updating

```
cd ~/tessera && git pull
docker compose -f docker-compose.prod.yml --env-file deploy.env up -d --build
```

A new migration file is not applied by a restart, because Postgres only runs the migrations folder
when the volume is new. Apply it by hand:

```
docker compose -f docker-compose.prod.yml --env-file deploy.env exec -T postgres \
  psql -U tessera -d tessera -v ON_ERROR_STOP=1 -f /docker-entrypoint-initdb.d/005_example.sql
```
