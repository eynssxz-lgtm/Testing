# Discord Order Bot

A Discord.py bot with globally registered `/order`, `/queue`, `/order-channel`,
`/vouch`, `/vouch-channel`, `/say`, `/sticky`, `/giveaway`, `/voided`,
`/voided-channel`, and `/void send` commands.
Orders have gray Processing, Complete, and Cancel buttons. Marking an order
Complete updates its card with the completion template and posts the warranty
policy reminder separately in the order channel, and DMs the ticket owner a
Components V2 warranty notice with a button linking to their latest vouch.
Vouches are posted as Discord Components V2 containers with the ticket owner,
item, Philippine date and time, feedback, and proof image.

## Run locally or on Railway

1. Set the `DISCORD_TOKEN` environment variable to your bot token.
2. Install dependencies with `pip install -r requirements.txt`.
3. Start the worker with `python bot.py` (Railway also recognizes the included
   `Procfile`).
4. Invite the bot with the `bot` and `applications.commands` scopes. It needs
   permission to view and send messages in the order, ticket, vouch, say, and
   void-announcement channels, and to attach files in the vouch channel. Staff
   need **Manage Server** to configure destination channels, **Manage Messages**
   to change order status or use `/say`, and **Manage Roles** to configure or
   apply the voided role and send void announcements.
5. In your server, run `/order-channel` and `/vouch-channel` to select the
   destinations. Submit orders with `/order` in the relevant ticket channel, then
   use `/queue` there to post its latest order details (the ticket owner must have
   an explicit member view permission; support defaults to the command user, or
   can be selected with the `support` option). The server must have a custom emoji
   named `hearts7` for the queue decoration. Use `/vouch` with the buyer,
   item, feedback, and an image attachment to preview a vouch, then confirm
   sending it or cancel. Use `/say` with a message to post it as the bot in the
   channel where the command was entered.
   Use `/sticky message:<text>` in a channel to keep that text at the bottom;
   run `/sticky` again without a message to remove it.
   Start a giveaway with `/giveaway start prize:<prize> host:<member>
   duration:<duration> winners:<count>`. Duration accepts values such as `30m`,
   `2h`, or `1d12h`. Requirement roles can be supplied as comma-separated role
   names or mentions, and an image attachment is optional.
   Configure the server's voided role with `/voided role:<role>`; run it again
   without a role to clear the setting. Once the latest order in a ticket is
   complete, run `/voided channel:<channel>` to apply that role to the channel
   owner. A confirmed `/vouch` for the same buyer and item removes the role.
   Set the announcement destination with `/voided-channel channel:<channel>`,
   then use `/void send user:<member> reason:<text>` to post the latest pending
   order's void notice and reason there.

The commands are registered globally and can take up to an hour to appear in
Discord after the first deployment.

Channel settings, order statuses, and pending voided orders are stored in SQLite.
Railway's filesystem is ephemeral by default; attach a persistent volume and set
`DATABASE_PATH` to a file on that volume (for example `/data/orders.sqlite3`)
to keep them across redeployments. Without a volume, data is kept only for the
current deployment.
