# Deckhand on uffda hub

The desktop opens an outbound WebSocket. The Worker routes calls to the signed-in desktop and stores one optional backup per account in a SQLite Durable Object. The desktop still works without the Worker. Users connect an agent once to [uffda hub](https://uffdahub.com/developers/#gateway). The Deckhand endpoint accepts only a signed, single-use hub pass for this app.

## Desktop setup and updates

Open [Deckhand downloads](https://uffdahub.com/apps/deckhand#install) on the computer connected to the Stream Deck +. Choose the [Windows x64 installer](../docs/windows.md) or the [Linux x86-64 AppImage](../README.md#install). Select Deckhand in UffdaHub Desktop. Close any other Stream Deck controller, then check the device in **Connections**.

Choose **Updates** in UffdaHub and approve the download in your browser. Users of the older separate Linux download run the AppImage once to migrate. The Git update timer applies only to the standalone Linux source installation.

## Test locally

Use Node 24, the desktop’s Linux dependencies and Python 3.11 or newer. From this directory, run `npm ci`, `npm run check` and `npm test`. The integration test also needs a checkout of the private hub repository in `../../uffda` with its npm dependencies installed. Set `UFFDA_REPO` to override that path. The test uses local Miniflare instances and a disposable desktop home. It exercises sign-in, per-account storage, restore, live tool calls, command approval boundaries and sign-out. No production credentials are needed.

## Deployment checklist

1. Choose the Cloudflare account hosting uffda hub. Check the custom domain, `PUBLIC_URL`, `ACCOUNTS` migration and `HUB` binding in [wrangler.jsonc](wrangler.jsonc). Deploy the Worker with `npx wrangler deploy` before adding the hub’s binding back to Deckhand. Sign-in stays unavailable until client registration is complete.
2. List Deckhand at `https://deckhand.uffdahub.com` with public signup off. Register `https://deckhand.uffdahub.com/auth/uffda/callback` and back-channel logout at `https://deckhand.uffdahub.com/auth/uffda/logout`. Store the issued values as Worker secrets with `npx wrangler secret put UFFDA_CLIENT_ID` and `npx wrangler secret put UFFDA_CLIENT_SECRET`. Keep them out of the desktop and repository.
3. Deploy the hub with a `DECKHAND` service binding and matching `SERVICE_HOSTS` entry. In the app’s **Connected agents** section, enter `https://deckhand.uffdahub.com/mcp` and choose **Save and load tools**. Repeat after changes to [the tool manifest](../deckhand/tools.json).
4. Sign in on the desktop and refresh an existing agent’s tools. Try `deckhand_deck_list_screens`. Pause the desktop and confirm calls report that the desktop must connect. Resume and verify the same agent works without another OAuth prompt.

The browser carries the one-use code back to loopback. The desktop retains its PKCE verifier and stores the resulting session in a user-only file. A new login replaces the old desktop session. The Worker retains a session fingerprint and rotating hub refresh token for up to 60 days. Live requests time out and are never queued for a later session. Backups are opt-in, revision checked and separate from live tool access.
