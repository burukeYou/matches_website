(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.AppleScores = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
const APPLE_ORIGIN = "https://api.sports.apple.com/v3/en-us";
const EVENT_ID = /^umc\.cse\.[a-z0-9]{15,40}$/;

const LIVE_STATUS = {
  InProgress: "live",
  Final: "finished",
};

const EVENT_STATUS = {
  PreGame: "scheduled",
  Delayed: "delayed",
  InProgress: "live",
  Final: "final",
  Postponed: "postponed",
  Canceled: "canceled",
  Cancelled: "canceled",
  Suspended: "suspended",
};

function list(value) {
  return Array.isArray(value) ? value : [];
}

function text(value) {
  return typeof value === "string" ? value.trim() : "";
}

function scalar(value) {
  if (typeof value === "number" && Number.isFinite(value)) {
    return Number.isInteger(value) ? value : value;
  }
  if (typeof value === "string" && value.trim() && Number.isFinite(Number(value))) {
    const number = Number(value);
    return Number.isInteger(number) ? number : number;
  }
  return null;
}

function statistic(entries, name = "Score") {
  const row = list(entries).find(item => item && item.statisticType && item.statisticType.name === name);
  return row ? scalar(row.value) : null;
}

function stats(entries, limit) {
  return list(entries)
    .filter(item => item && item.statisticType && typeof item.statisticType.name === "string" && scalar(item.value) !== null)
    .slice(0, limit)
    .map(item => ({ name: item.statisticType.name, value: scalar(item.value) }));
}

function currentClock(clock) {
  return clock && clock.current && typeof clock.current === "object" ? clock.current : null;
}

function periodLabel(clock) {
  const current = currentClock(clock);
  if (!current) return "";
  const period = current.period && typeof current.period === "object" ? current.period : {};
  const type = text(period.type);
  const index = Number(period.index);
  const subdivision = text(period.subdivision);
  const activity = current.clockActivityStatus && typeof current.clockActivityStatus === "object"
    ? current.clockActivityStatus
    : {};
  if (activity.isIntermission || /halftime/i.test(text(activity.breakType)) || /halftime/i.test(subdivision)) return "HT";
  if (type === "Half" && index === 1 && /end/i.test(subdivision)) return "HT";
  if (type === "Half" && index === 1) return "1H";
  if (type === "Half" && index === 2) return "2H";
  if (/extra/i.test(type)) return index === 2 ? "ET2" : "ET1";
  if (/penalt/i.test(type)) return "PEN";
  return "";
}

function clockText(clock) {
  const current = currentClock(clock);
  if (!current || typeof current.minutes !== "number" || !Number.isFinite(current.minutes)) return "";
  const seconds = typeof current.seconds === "number" && Number.isFinite(current.seconds) ? current.seconds : 0;
  return `${Math.trunc(current.minutes)}:${String(Math.trunc(seconds)).padStart(2, "0")}`;
}

function isSoccer(event) {
  return text(event && event.sport && event.sport.name).toLowerCase() === "soccer";
}

function sides(event) {
  const found = { home: null, away: null };
  list(event && event.competitors).forEach(row => {
    const qualifier = text(row && row.competitor && row.competitor.qualifier).toLowerCase();
    if (qualifier === "home") found.home = row;
    else if (qualifier === "away") found.away = row;
  });
  return found;
}

function liveRow(event) {
  const id = text(event && event.canonicalId);
  if (!EVENT_ID.test(id) || !isSoccer(event)) return null;
  const status = LIVE_STATUS[text(event.progressStatus)];
  if (!status) return null;
  const { home, away } = sides(event);
  if (!home || !away) return null;
  return {
    status,
    clock: clockText(event.clock),
    period: periodLabel(event.clock),
    home_score: statistic(home.score && home.score.scoreEntries),
    away_score: statistic(away.score && away.score.scoreEntries),
  };
}

function venueOf(event) {
  const venue = list(event && event.venues)[0];
  if (!venue || typeof venue !== "object") return null;
  const location = venue.location && typeof venue.location === "object" ? venue.location : {};
  const name = text(venue.name);
  const city = text(location.city);
  const country = text(location.country);
  if (!name && !city && !country) return null;
  return { name, city, country };
}

function competitorView(row) {
  const team = row && row.competitor ? row.competitor : {};
  return {
    id: text(team.canonicalId),
    name: text(team.displayName),
    qualifier: text(team.qualifier),
    score: statistic(row && row.score && row.score.scoreEntries),
    logo: "",
  };
}

function lineScores(event) {
  const { home, away } = sides(event);
  const rows = [home, away].filter(Boolean).map(row => {
    const team = row.competitor || {};
    const values = list(row.score && row.score.lineScore).map(item => statistic(item && item.score));
    return {
      name: text(team.displayName),
      qualifier: text(team.qualifier),
      id: text(team.canonicalId),
      values,
    };
  });
  return rows.some(row => row.values.some(value => value !== null)) ? rows : [];
}

function teamStats(event) {
  const { home, away } = sides(event);
  return [home, away].filter(Boolean).map(row => {
    const team = row.competitor || {};
    return {
      id: text(team.canonicalId),
      name: text(team.displayName),
      qualifier: text(team.qualifier),
      stats: stats(team.statistics, 30),
    };
  });
}

function players(event) {
  const { home, away } = sides(event);
  const rows = [];
  [home, away].filter(Boolean).forEach(row => {
    const team = row.competitor || {};
    list(team.members).forEach(member => {
      const name = text(member && member.displayName);
      if (!name) return;
      rows.push({
        id: text(member.canonicalId),
        teamId: text(team.canonicalId),
        name,
        team: text(team.displayName),
        qualifier: text(team.qualifier),
        position: text(member.position),
        stats: stats(member.statistics, 25),
      });
    });
  });
  return rows;
}

function broadcasts(event) {
  return list(event && event.broadcasts).map(item => {
    const localized = list(item && item.localizedName)[0];
    return text(localized && localized.text) || text(item && item.name);
  }).filter(Boolean);
}

function eventView(event) {
  const id = text(event && event.canonicalId);
  if (!EVENT_ID.test(id)) {
    const error = new Error("Invalid event");
    error.status = 400;
    throw error;
  }
  const { home, away } = sides(event);
  const stamp = event.schedule && event.schedule.duration ? event.schedule.duration.start : null;
  const start = typeof stamp === "number" && Number.isFinite(stamp) ? new Date(stamp * 1000).toISOString() : null;
  return {
    id,
    title: text(event.shortName),
    league: text(event.league && event.league.abbreviation),
    startTime: start,
    status: EVENT_STATUS[text(event.progressStatus)] || "unknown",
    clock: clockText(event.clock),
    period: periodLabel(event.clock),
    venue: venueOf(event),
    competitors: [home, away].filter(Boolean).map(competitorView),
    lineScores: lineScores(event),
    teamStats: teamStats(event),
    players: players(event),
    broadcasts: broadcasts(event),
    fetchedAt: new Date().toISOString(),
  };
}

async function appleJson(path) {
  const response = await fetch(`${APPLE_ORIGIN}/${path}`, {
    headers: {
      Accept: "application/json",
      "User-Agent": "FIFA2026StreamingGuide/1.0",
    },
    signal: AbortSignal.timeout(12000),
  });
  if (!response.ok) {
    const error = new Error(`upstream ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

return {
  EVENT_ID,
  appleJson,
  liveRow,
  eventView,
};
});
