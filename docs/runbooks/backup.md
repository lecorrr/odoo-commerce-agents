# Backups, and getting them back

`make backup` copies what the shop cannot make again into `backups/<time>/`, while the shop works:

| File | What it holds |
|---|---|
| `odoo.dump` | Products, orders, customers, articles, and the chats as the team sees them |
| `hub.dump` | Conversations, work that waits, what the assistant did and why |
| `n8n.dump` | Workflows, their credentials (encrypted) and their last runs |
| `odoo-files.tar.gz` | Pictures and documents of Odoo |
| `env` | `.env`: passwords, the keys of every service, and the key that opens n8n's credentials |
| `SHA256SUMS` | Checked before a restore, so that half a copy is not put back |

Images and certificates are not in it: they are made again. For a shop in its first weeks a copy takes
three seconds and 10 MB.

A copy holds the shop as it was at that moment. With one copy a night the worst day costs a day of
orders and chats. If that is too much, copy more often.

## 1. Every night

The first line of the crontab in [going live](../GO_LIVE.md#8-keep-it-running) makes the copy, keeps
the newest 14, and then calls an outside watcher. The watcher writes to you on the day when the call
does not come.

## 2. Away from the machine

A copy on the same disk dies with that disk. [restic](https://restic.net) carries the folder away,
encrypted, and sends only what is new. It can write to another machine over SSH, or to S3 and most
other storage.

```bash
sudo apt install restic
```

```bash
(umask 077 && openssl rand -hex 32 > ~/.restic-password)
```

**Write this password down somewhere else.** Without it nobody opens the copies, and after a fire this
file is gone with the rest.

Put these two lines at the top of `crontab -e`, and type them with `export` in front when you call
restic by hand:

```
RESTIC_REPOSITORY=sftp:you@other-machine:/srv/shop-backups
RESTIC_PASSWORD_FILE=/home/you/.restic-password
```

Once, to begin:

```bash
restic init
```

The second line of the crontab in going live does the rest. To see what is there:

```bash
restic snapshots
```

## 3. Put one back

```bash
make restore FROM=backups/20261224T094918Z
```

```bash
make up
```

The first command checks the copy, asks you to type `restore`, stops the shop and replaces all three
databases and the files. On a small shop both together take a minute.

Then compare the shop with the world, which has gone on since the copy was made:

- **Marketplaces.** Orders of Prom since then, and those of Rozetka that are still open, come in again
  by themselves within a minute, and wait to be accepted again. **Some of them may already be on their
  way.** Look into the account of the post before you ship anything.
- **Parcels.** Waybills made since then exist at the post, and Odoo has never heard of them. When a
  delivery that is in the copy is validated once more, Odoo finds its waybill by the mark on it and
  orders no second one. Parcels of later orders are only in the post's own account.
- **Orders from the chat** since then are gone, and so are the chats. The customers still have the
  messages with their order's number in Telegram, Instagram or Messenger, and so does the shop's own
  account there.
- **Stock.** Exchange with 1C, or count what was sold since then.
- **Keys.** If `make keys` ran since then, Odoo knows the old ones again: run it once more.

## 4. On a new server

Take the same version of the project, put the folder of the backup into its `backups/`, and give it
the settings of the old server:

```bash
cp backups/20261224T094918Z/env .env
```

```bash
make build
```

Then go on with section 3, and lead the names in DNS to the new server. Caddy gets new certificates
by itself. The old server has to be off, or both answer the same customers.

## 5. The drill

A copy that nobody has put back is a hope. Do this now, then every few months, and after every change
to the way backups are made.

Take a machine with Docker and without a shop, such as your own. Get the project in the same version
and the newest folder out of restic:

```bash
restic restore latest --target .
```

```bash
make drill FROM=backups/20261224T094918Z
```

It sets the shop up from this folder alone and says how many minutes that took: this is how long your
customers would wait. Look for the last orders and chats in it. `make purge` deletes it afterwards.

With its keys such a copy would answer the real customers and order real parcels. So the drill leaves
all keys of the shop out of the new `.env`, and `odoo neutralize` takes those out of the database that
are kept there, switches the schedules off and puts a red banner over every screen.
