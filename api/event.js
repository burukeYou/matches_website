const { EVENT_ID, appleJson, eventView } = require("../lib/apple-scores");

function eventId(req) {
  const host = req.headers && (req.headers.host || req.headers.Host) || "localhost";
  try {
    return new URL(req.url || "/", `http://${host}`).searchParams.get("id") || "";
  } catch {
    return "";
  }
}

module.exports = async function handler(req, res) {
  if (req.method && req.method !== "GET") {
    res.setHeader("Allow", "GET");
    res.status(405).json({ error: "Method not allowed" });
    return;
  }
  const id = eventId(req);
  if (!EVENT_ID.test(id)) {
    res.setHeader("Cache-Control", "no-store");
    res.status(400).json({ error: "Invalid event ID" });
    return;
  }
  try {
    const document = await appleJson(`query/${id}`);
    const event = document && document.content && document.content.event;
    if (!event || event.canonicalId !== id) throw new Error("unexpected event");
    const view = eventView(event);
    const cache = view.status === "final"
      ? "public, max-age=604800, s-maxage=604800"
      : "public, max-age=45, s-maxage=45";
    res.setHeader("Cache-Control", cache);
    res.status(200).json(view);
  } catch (error) {
    console.error("event detail failed", error && error.message);
    res.setHeader("Cache-Control", "no-store");
    res.status(502).json({ error: "Event details unavailable" });
  }
};
