# Discord Order Bot

A Discord.py bot with globally registered `/order`, `/queue`, `/order-channel`,
`/vouch`, `/vouch-channel`, `/voided`, `/say`, `/sticky`, `/autoresponder`,
`/giveaway`, `/void`, and `/tip` commands.
Orders have gray Processing, Complete, and Cancel buttons. Marking an order
Complete updates its card with the completion template and posts the warranty
policy reminder separately in the channel where `/order` was used, with the
order channel as a fallback, and DMs the ticket owner a
Components V2 “warranty activated” notice with a button linking to their latest
vouch. The DM is attempted independently of the warranty reminder post.
Vouches are posted as Discord Components V2 containers with the ticket owner,
item, Philippine date and time, feedback, and proof image.

## Run locally or on Railway

1. Set the `DISCORD_TOKEN` environment variable to your bot token.
2. Install dependencies with `pip install -r requirements.txt`.
3. Start the worker with `python bot.py` (Railway also recognizes the included
   `Procfile`).
4. Invite the bot with the `bot` and `applications.commands` scopes. It needs
   permission to view and send messages in the order, ticket, vouch, say, tip,
   and void-announcement channels, and to attach files in the vouch channel. It
   also needs **Manage Messages** in channels where it should delete autoresponder
   triggers. Staff need **Manage Server** to configure destination channels,
   **Manage Messages** to change order status, manage autoresponders, or use
   `/say`, and **Manage Roles** to configure the voided role and send void
   announcements. The bot also needs **Manage Roles**, with its highest role
   above the configured buyer role.
5. In your server, run `/order-channel` and `/vouch-channel` to select the
   destinations. Submit orders with `/order` in the relevant ticket channel,
   and use the `buyer` field to select the buyer. Then use `/queue` there to post
   the ticket-specific details of its latest order using the same card format as
   `/order`, with you listed as support.
   Add automatic replies with `/autoresponder add trigger:<text> text:<text>
   image:<image>`; text and image are optional, but at least one is required.
   When someone sends the trigger, the bot deletes that message and sends the
   configured response.
   Edit one with `/autoresponder edit trigger:<text> text:<text> image:<image>`
   or remove it with `/autoresponder remove trigger:<text>`.
   Use `/vouch` with the item,
   feedback, and an image attachment to preview a vouch as the buyer who ran
   the command, then confirm to post it in both the configured vouch channel
   and the channel where `/vouch` was run, or cancel. Use `/say` with a message
   to post it as the bot in the channel where the command was entered.
   Use `/sticky message:<text>` in a channel to keep that text at the bottom;
   run `/sticky` again without a message to remove it.
   Start a giveaway with `/giveaway start prize:<prize> host:<member>
   duration:<duration> winners:<count>`. Duration accepts values such as `30m`,
   `2h`, or `1d12h`. Requirement roles can be supplied as comma-separated role
   names or mentions, and an image attachment is optional.
   Reroll ended giveaways with
   `/giveaway reroll message_id:<message_id> winners:<count>`.
   Set the void announcement destination with
   `/void channel channel:<channel>`, then use
   `/void send user:<member> item:<text> reason:<text>` to post the void notice
   there.
   Configure the role assigned to buyers when an order is completed with
   `/voided role:<role>`. The role is removed after the buyer vouches for the
   item they purchased.
   Set the tip destination with `/tip channel channel:<channel>`, then use
   `/tip send amount:<text>` from the ticket channel to post the tip for the
   buyer on that ticket's latest order.

The commands are registered globally and can take up to an hour to appear in
Discord after the first deployment.

Channel settings, order statuses, and pending voided orders are stored in SQLite.
Railway's filesystem is ephemeral by default; attach a persistent volume and set
`DATABASE_PATH` to a file on that volume (for example `/data/orders.sqlite3`)
to keep them across redeployments. Without a volume, data is kept only for the
current deployment. Relative `DATABASE_PATH` values are resolved from the
directory containing `bot.py`.
