# A new version, and the way back

Sections 1 to 4 have been done with a running shop: an upgrade that changes the hub's tables and an
Odoo module, one that fails half-way, and all three ways back.

## 1. Before

- Read the lines "Upgrading" in the [changelog](../../CHANGELOG.md), from the version you have to the
  one you want.
- Choose a quiet hour. Customers can write all the time, but for a while they notice something:

| What | Is away for | What a customer sees |
|---|---|---|
| Odoo | half a minute | The assistant goes on, answers questions about delivery or returns, and about products says that it cannot check them right now |
| The hub | 10 seconds | Nothing in Telegram, Instagram and Messenger, which send a message again when nobody takes it. In the website's chat a button to send it again |
| The website | 15 seconds | A page that asks to try again in a minute |
| n8n | 20 seconds, when it changed | Nothing |

- Make a backup, and note its name:

```bash
make backup
```

## 2. The upgrade

```bash
git fetch --tags && git checkout v0.2.0
```

```bash
make up
```

`make up` adds the variables that the new version brings to `.env`, builds the images, and then goes
from the inside to the outside: the hub's tables, Odoo with its modules, and last the hub, n8n and the
website. It ends when all of them are healthy. Afterwards:

```bash
make status
```

Write to the assistant once yourself, and open one order in Odoo.

## 3. When it stops half-way

`make up` ends with an error, and the parts that customers see go on in the old version.

| The last lines name | What happened | Where to read more |
|---|---|---|
| `Building` | The new images were not made. Nothing has changed | The lines above it |
| `migrate` | The hub's tables could not be changed. Nothing else has changed | The lines above it |
| `odoo-setup` | A module could not be upgraded, and Odoo is away. Its last step was undone by itself | `docker compose logs odoo-setup` |
| `api`, `worker`, `web`, `n8n` | It started and is not healthy | `docker compose logs <name>` |

If the reason is not clear within minutes, go back and look at it in peace.

## 4. The way back

**The version you came from, as long as the hub's tables are the same:**

```bash
git checkout v0.1.0
```

```bash
make up
```

If the tables have changed, this stops within seconds, says so and touches nothing. Then choose:

**Keep what customers did since the upgrade.** While the newer version is still checked out, take its
changes of the tables back. The number is that of the newest file in
`src/commerce_hub/store/migrations/versions` of the older version:

```bash
docker compose run --rm --no-deps migrate migrate --to 0001
```

Then check out the older version and `make up`, as above. This loses only what the newer version kept
in its new columns.

**Everything as it was before the upgrade.** Slower and safer, and right when the data itself is
damaged. It loses the orders and chats since the backup, so do it soon or not at all:

```bash
git checkout v0.1.0
```

```bash
make restore FROM=backups/20261224T094918Z
```

```bash
make up
```

On a small shop this takes a minute. What to look at afterwards: [backups](backup.md#3-put-one-back).

## 5. What the project stands on

- **Odoo.** The tag of the image in `odoo/Dockerfile` ends with a date. Take a newer one every month:
  it brings the corrections of Odoo 20. After the build `make test-odoo` says whether our modules
  still agree with it. Odoo 21 is another matter: it needs its own scripts to change the database, and
  our modules will need changes.
- **PostgreSQL.** A newer 18 needs nothing. A new major version cannot read the old files and begins
  with an empty folder beside them. So make a backup, change the tag, `make restore`, `make up`.
- **n8n** changes its own tables when it starts and has no way back without a backup. The tag is in
  `compose.yaml`; it brings security corrections, so do not let it grow old.
- **Python and JavaScript packages** come from `uv.lock` and `web/pnpm-lock.yaml`. CI looks for known
  holes in them on every push.
