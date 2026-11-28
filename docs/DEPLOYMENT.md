# Deployment, with Google sign-in

The app runs on one Linux server with Docker. Only the web page is exposed to the internet (over HTTPS);
the backend is reachable only from inside Docker. Visitors sign in with Google, and only the addresses
you list can use the app. There are no passwords or user accounts to manage.

## What you need

- A server with Docker and the Compose plugin. Suggested: 4 GB of memory (the speech-to-text model needs a good part of it).
- A domain or subdomain with a DNS `A` record pointing to the server.
- Ports 80 and 443 open.

## Cloud Run

An alternative to a server: no domain or Caddy needed, and the app gets a free `https://....run.app` address.
It runs only while someone uses it, so the first visit after a quiet period is slow. Billing must be enabled
on the project (the free trial counts).

1. Sign in with the account that owns the project: `gcloud auth login`
2. Run `deploy/deploy_cloud_run.sh PROJECT_ID GOOGLE_ACCOUNT`. The first run prints your app address and stops.
3. Create the Google sign-in client (section 1 below) with the redirect URI the script printed.
4. Fill in `frontend/.streamlit/secrets.toml` (section 2 below) with that `redirect_uri`.
5. Store both secrets, from the project folder:

```bash
sed -n 's/^ANTHROPIC_API_KEY=//p' .env | tr -d '\n' | gcloud secrets create anthropic-api-key --data-file=- --project=PROJECT_ID
```

```bash
gcloud secrets create streamlit-secrets --data-file=frontend/.streamlit/secrets.toml --project=PROJECT_ID
```

6. Run the script again. It builds, deploys and prints the address.

To change who has access, edit `secrets.toml`, run
`gcloud secrets versions add streamlit-secrets --data-file=frontend/.streamlit/secrets.toml --project=PROJECT_ID`,
and run the script again.

## Server on Google Cloud (free trial)

New customers get $300 of credit for 90 days. A payment method is required, and nothing is charged unless you
upgrade to a paid account. When the trial ends the server stops. The credit does not pay for the Anthropic key.
Check the [current terms](https://docs.cloud.google.com/free/docs/free-cloud-features) when you sign up.

1. Sign up at [cloud.google.com/free](https://cloud.google.com/free) and create a project.
2. **Compute Engine > Create instance:** machine type `e2-medium` (4 GB), boot disk Ubuntu 24.04 LTS (x86) with 30 GB,
   and tick **Allow HTTP traffic** and **Allow HTTPS traffic**.
3. **VPC network > IP addresses:** change the server's external IP from ephemeral to static, so it survives restarts.
4. Point a domain or subdomain at that IP. [DuckDNS](https://www.duckdns.org/) gives free subdomains.
5. Click **SSH** next to the server, and install Docker:

```bash
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 docker-buildx git
```

```bash
sudo usermod -aG docker $USER
```

Close the SSH window and open it again, so the last command takes effect.

## 1. Create the Google sign-in client (once)

In [Google Cloud Console](https://console.cloud.google.com/), create or pick a project, then open **Google Auth Platform**:

1. Fill in the app details (consent screen) with audience **External**.
2. While the app is in **Testing**, add every allowed address as a test user (or publish the app).
3. Create a client of type **Web application**.
4. Add the authorized redirect URI `https://YOUR_DOMAIN/oauth2callback`.
5. Keep the client ID and client secret.

## 2. Configure the server

The repository is private, so give the server a read-only key. On the server:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N "" && cat ~/.ssh/id_ed25519.pub
```

Add the printed line in GitHub under the repository's **Settings > Deploy keys** (leave write access off). Then:

```bash
git clone git@github.com:noy19988/wonderful-fde-assignment.git && cd wonderful-fde-assignment
```

```bash
cp .env.example .env
```

Put `ANTHROPIC_API_KEY` and `DOMAIN` in `.env`.

```bash
cp frontend/.streamlit/secrets.toml.example frontend/.streamlit/secrets.toml
```

In `secrets.toml`, set `allowed_emails`, the client ID and secret, a random `cookie_secret`, and
`redirect_uri = "https://YOUR_DOMAIN/oauth2callback"`.

## 3. Start

Download the public data (a few minutes), then start everything:

```bash
docker compose run --rm backend python refresh_data.py
```

```bash
docker compose up -d --build
```

If you skip the download, the backend does it on its first start, and until it finishes the page says
"Backend is not running".

Open `https://YOUR_DOMAIN`. Check that an allowed account gets in and another account does not.

## Day to day

- **Add or remove a person:** edit `allowed_emails`, then `docker compose restart frontend`.
- **Update the app:** `git pull`, then `docker compose up -d --build`.
- **Logs:** `docker compose logs -f`.

## Good to know

- Conversations are shared: everyone who is allowed in sees all of them and can delete them.
- Every question costs money on your Anthropic key. Set a spending limit in the Anthropic Console.
- Docker volumes keep the data, conversations and model across updates. `docker compose down -v` deletes them.

## Trying sign-in on your own computer

Create `frontend/.streamlit/secrets.toml` as above with `redirect_uri = "http://localhost:8501/oauth2callback"`,
add that same URI to the Google client, and run the app as in the README. Without the file, the app runs with no sign-in.
