# Week 0 setup

About 6 to 8 hours spread over 3 days. Do the steps in order. Never commit keys: they go in
`backend/.env`, which git ignores.

## Day 1: run the scaffold locally

1. Install Docker Desktop, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node 22.
2. Create an empty **public** GitHub repo called `tessera`, then push this folder:
   ```bash
   cd tessera
   git remote add origin git@github.com:<you>/tessera.git
   git push -u origin main
   ```
3. Start everything and load the test users:
   ```bash
   make up
   make seed
   curl localhost:8000/health
   curl -H "X-Dev-User: zoya.guest@gmail.com" "localhost:8000/search?q=sponsor"
   ```
   Zoya gets no hits. Aditi gets the sponsor contract. That's the permission filter working.
4. Run the tests:
   ```bash
   export TESSERA_DATABASE_URL=postgresql://tessera_app:tessera_app@localhost:5432/tessera
   export TESSERA_ADMIN_DATABASE_URL=postgresql://tessera:tessera@localhost:5432/tessera
   make test
   ```
   Expect 52 passed.
5. Open the Actions tab on GitHub. CI should go green on your first push.

## Day 2: free accounts

| Service | What to do | What you save in `.env` |
| --- | --- | --- |
| **Groq** | Sign up at console.groq.com, create an API key. Check the free limits shown in your console | `GROQ_API_KEY` |
| **Neon** | Create project `tessera`. It's only for CI branches (week 9), since the real database runs on the Oracle VM. Optional for now | Nothing yet |
| **Oracle Cloud** | Sign up (card needed for verification). Pick **Mumbai or Hyderabad as home region, it can't be changed later**. Create an Ampere A1 VM, 4 OCPU, 24 GB RAM, Ubuntu, 100 to 200 GB boot volume. If it says out of capacity, retry daily or try another availability domain | SSH key, VM IP |
| **Vercel** | Sign in with GitHub. Nothing else until week 3 | |

Oracle is the only slow one. Start it on day 2 so capacity issues don't block week 4.

## Day 3: the test workspace

Create three Google accounts (Gmail is fine) to mirror the seed data:

| Person | Role | Can see |
| --- | --- | --- |
| Aditi | Admin, owns everything | All folders |
| Rahul | Core team member | `Core team` folder, `Everyone` folder |
| Zoya | Guest | `Guests` folder only |

In **Aditi's Drive**, create four folders and share them:

- `Admin only`: not shared. Put the sponsor contract and treasurer notes here.
- `Core team`: shared with Rahul. Budget, meeting notes, vendor list.
- `Guests`: shared with Zoya and Rahul. Speaker welcome pack, venue map.
- `Everyone`: link-shared ("anyone with the link"). FAQ, event schedule.

Put 8 to 10 short Google Docs across them to start, and grow to about 40 by week 2. Write them
like a real club would: budgets with numbers, meeting decisions, names, dates. Realistic content
makes better eval questions later.

Two Google Cloud steps for week 1:

1. At console.cloud.google.com create project `tessera-dev` and enable the **Google Drive API**.
2. Configure the OAuth consent screen as **External**, leave it in **Testing**, add Aditi, Rahul
   and Zoya as test users. Create an OAuth client (type Web application) with redirect URI
   `http://localhost:8000/auth/google/callback`. Save the client ID and secret in `.env`.

Testing mode allows up to 100 test users, enough for a club. Refresh tokens in testing mode can
expire after about a week, so expect to re-consent occasionally during development.

### Notion

Create a Notion workspace as Aditi, invite Rahul as a member, and make a few pages: one private
to Aditi, one shared with Rahul, one shared to the web.

One design point to settle in week 2: Notion's public API does not appear to return a page's
sharing list (verify this in their docs). The likely approach is a **public OAuth integration
per user**: each person connects their own Notion, and the pages their token can reach become
their `user:` principals. Write the decision up as `docs/decisions/0006-notion-permissions.md`.

### Groups on Gmail accounts

Google Groups membership can't be read through the Admin SDK for plain Gmail accounts. For the
test workspace, share folders with individual emails. Group support comes later with a real
Workspace domain, or a manual group mapping for the club.

## Done when

- [ ] Repo on GitHub, CI green
- [ ] `make up && make seed` works, Zoya's sponsor search returns nothing
- [ ] Groq key and Oracle VM (or at least the account) ready
- [ ] Three Google accounts with shared folders and 8 or more docs
- [ ] Google Cloud project with Drive API and OAuth client
- [ ] Notion workspace with pages at three access levels
