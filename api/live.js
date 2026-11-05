const { appleJson, liveRow } = require("../lib/apple-scores");

module.exports = async function handler(req, res) {
  if (req.method && req.method !== "GET") {
    res.setHeader("Allow", "GET");
    res.status(405).json({ error: "Method not allowed" });
    return;
  }
  try {
    const document = await appleJson("query/live");
    const matches = {};
    (Array.isArray(document.live) ? document.live : []).forEach(event => {
      const row = liveRow(event);
      if (!row || !event || !event.canonicalId) return;
      matches[event.canonicalId] = row;
    });
    res.setHeader("Cache-Control", "public, max-age=15, s-maxage=15");
    res.status(200).json({ updated_at: new Date().toISOString(), matches });
  } catch (error) {
    console.error("live scores failed", error && error.message);
    res.setHeader("Cache-Control", "no-store");
    res.status(502).json({ error: "Live games could not be updated." });
  }
};
