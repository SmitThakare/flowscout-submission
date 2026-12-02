"""Slack Socket Mode app with a webhook fallback. Handlers are module-level for testing."""
import os
import sys
from datetime import date
from urllib.parse import urlsplit

import httpx
from slack_bolt import App

from flowscout.render.account_view import next_moves, pitch_guidance
from flowscout.render.markdown import clean_quote, date_label, first_dated_source

USAGE = "usage: /flowscout ping"


def handle_flowscout(ack, command, respond) -> None:
    ack()
    text = (command.get("text") or "").strip()
    respond("pong" if text == "ping" else USAGE)


def handle_review_action(ack, body, respond, deps) -> None:
    from flowscout import service

    ack()
    try:
        run_id, opp_id, verdict = body["actions"][0]["value"].split("|")
        user = body.get("user") or {}
        reviewer = user.get("name") or user.get("username") or user.get("id") or "slack"
        service.review_opportunity(run_id, opp_id, verdict, "", reviewer, deps)
        title = next(o.title for o in service.get_run(run_id, deps).opportunities if o.id == opp_id)
    except (KeyError, ValueError, IndexError, TypeError, StopIteration):
        respond("Could not record that review: unknown run or opportunity, or bad button value.",
                replace_original=False)
        return
    except Exception as exc:  # noqa: BLE001 - a Slack handler must never raise
        respond(f"Could not record that review: {exc}", replace_original=False)
        return
    respond(f"Recorded {verdict} for {title}", replace_original=False)


def create_slack_app(deps) -> App:
    # Placeholder token lets the app be built (and tested) without a workspace;
    # run_socket_mode requires the real SLACK_BOT_TOKEN.
    app = App(token=os.environ.get("SLACK_BOT_TOKEN", "xoxb-unset"),
              signing_secret=os.environ.get("SLACK_SIGNING_SECRET", "unused-in-socket-mode"),
              token_verification_enabled=False)
    app.command("/flowscout")(handle_flowscout)
    for action in ("review_approve", "review_reject"):
        app.action(action)(lambda ack, body, respond: handle_review_action(ack, body, respond, deps))
    for action in ("open_lead_source", "open_account_plan"):
        app.action(action)(lambda ack: ack())
    return app


def run_socket_mode(deps) -> None:
    from slack_bolt.adapter.socket_mode import SocketModeHandler

    os.environ["SLACK_BOT_TOKEN"]  # fail fast with KeyError if unset
    SocketModeHandler(create_slack_app(deps), os.environ["SLACK_APP_TOKEN"]).start()


def post_webhook(text: str, url: str | None = None, blocks: list | None = None) -> bool:
    url = url or os.environ.get("SLACK_WEBHOOK_URL")
    if not url:
        return False
    payload: dict = {"text": text}
    if blocks:
        payload["blocks"] = blocks
    try:
        return httpx.post(url, json=payload, timeout=10).status_code == 200
    except httpx.HTTPError:
        return False


def summary_blocks(run, *, interactive: bool = False, today: date | None = None) -> tuple[str, list[dict]]:
    base = os.environ.get("FLOWSCOUT_BASE_URL", "").rstrip("/")
    parsed = urlsplit(base)
    shareable = (parsed.scheme in ("http", "https") and parsed.hostname
                 and parsed.hostname not in {"localhost", "127.0.0.1", "::1", "0.0.0.0"})
    moves = next_moves(run, today or date.today(), n=1)
    text = f"Flowscout: {run.company.name} brief ready"
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": f"{run.company.name} — Flowcode opportunities"[:150]}},
    ]
    lines = []
    if run.meta.partial:
        partial = f"Partial run — {run.meta.partial_reason or 'incomplete'}"
        text = f"{partial}\n{text}"
        lines.append(partial)
    links = []
    if moves:
        move = moves[0]
        lead = next(o for o in run.opportunities if o.id == move.opportunity_id)
        lines.extend([lead.title, f"Next action: {move.next_step or pitch_guidance(move)}"])
        source = first_dated_source(lead, run.signals)
        if source:
            lines.append(f'Evidence ({date_label(source)}): “{clean_quote(source.quote)}”')
            if urlsplit(source.url).scheme in ("http", "https") and len(source.url) <= 3000:
                links.append({"type": "button", "action_id": "open_lead_source", "url": source.url,
                              "text": {"type": "plain_text", "text": "Open source"}})
    else:
        lines.append("No opportunities found.")
    blocks.append({"type": "section", "text": {"type": "plain_text", "text": "\n\n".join(lines)[:3000]}})
    if shareable:
        url = f"{base}/runs/{run.meta.run_id}"
        links.append({"type": "button", "action_id": "open_account_plan", "url": f"{url}#lead" if moves else url,
                      "text": {"type": "plain_text", "text": "Open account plan"}})
    if links:
        blocks.append({"type": "actions", "elements": links})
    if interactive and moves:
        blocks.append({"type": "actions", "block_id": f"review-{move.opportunity_id}", "elements": [
            {"type": "button", "action_id": f"review_{v}", "value": f"{run.meta.run_id}|{move.opportunity_id}|{v}",
             "text": {"type": "plain_text", "text": v.capitalize()}}
            for v in ("approve", "reject")]})
    return text, blocks


def post_run_summary(run, deps) -> None:
    """Post the run summary to Slack if configured; otherwise do nothing. Never raises."""
    token, channel, webhook = (os.environ.get(k) for k in ("SLACK_BOT_TOKEN", "SLACK_CHANNEL", "SLACK_WEBHOOK_URL"))
    try:
        if token and channel:
            from slack_sdk import WebClient

            text, blocks = summary_blocks(run, interactive=bool(os.environ.get("SLACK_APP_TOKEN")))
            WebClient(token=token).chat_postMessage(channel=channel, text=text, blocks=blocks)
        elif webhook:
            text, blocks = summary_blocks(run)
            if not post_webhook(text, webhook, blocks):
                print("warning: Slack webhook post failed", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"warning: Slack summary failed: {exc}", file=sys.stderr)
