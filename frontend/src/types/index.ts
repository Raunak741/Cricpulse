/** Mirrors the JSON the API sends. See backend/app/cricket/engine.py and routers/. */
export type Bucket = "0-5" | "6-10" | "11+";
export type CallOutcome = "dot" | "runs" | "boundary" | "wicket";
export type ExtraType = "wide" | "noball" | "bye" | "legbye";

export interface Score {
  runs: number;
  wickets: number;
  balls: number;
  overs: string;
  runRate: number;
  target: number | null;
  need: number | null;
  ballsLeft: number;
  requiredRate: number | null;
}
export interface Result {
  winner: string | null;
  text: string;
}

export interface Ball {
  type: "ball";
  matchId: string;
  seq: number;
  round: number;
  innings: number;
  over: number;
  ball: number;
  label: string;
  battingTeam: string;
  bowlingTeam: string;
  batterId: string;
  batter: string;
  nonStrikerId: string;
  nonStriker: string;
  bowlerId: string;
  bowler: string;
  runs: number;
  batRuns: number;
  extras: number;
  extraType: ExtraType | null;
  isLegal: boolean;
  isFour: boolean;
  isSix: boolean;
  freeHit: boolean;
  isWicket: boolean;
  wicket: {
    kind: string;
    playerId: string;
    player: string;
    how: string;
    runs: number;
    balls: number;
    fielder: string | null;
  } | null;
  symbol: string;
  text: string;
  batterScore: { runs: number; balls: number };
  score: Score;
  overRuns: number;
  overEnd: boolean;
  inningsEnd: boolean;
  matchEnd: boolean;
  next: { strikerId: string | null; nonStrikerId: string | null };
  result: Result | null;
  win: Record<string, number>;
  at: number;
  commentary: string | null;
  commentarySource: "ai" | "rules" | null;
}

export interface TeamRef {
  code: string;
  name: string;
}
export interface MatchSummary {
  id: string;
  status: "live";
  simulated: boolean;
  format: string;
  venue: string;
  home: string;
  away: string;
  teams: Record<string, TeamRef>;
  round: number;
  innings: number;
  battingTeam: string;
  bowlingTeam: string;
  score: Score;
  win: Record<string, number> | null;
  result: Result | null;
  scores: { battingTeam: string; runs: number; wickets: number; balls: number; overs: string }[];
  roundStartSeq: number;
  lastSeq: number;
  ballInterval: number;
  viewers: number;
}
export interface InningsSummary {
  round: number;
  innings: number;
  battingTeam: string;
  headline: string;
  score: string;
  highlights: string[];
  source: "ai" | "rules";
}
export interface PreviousMatch {
  round: number;
  result: Result;
  innings: { battingTeam: string; runs: number; wickets: number; balls: number }[];
}
export interface Match extends MatchSummary {
  toss: { winner: string; decision: string };
  squads: Record<string, { id: string; name: string; role: string }[]>;
  openPrediction: { round: number; innings: number; over: number; buckets: Bucket[] };
  previous: PreviousMatch | null;
  summaries: InningsSummary[];
}

/** Real cricket, from an outside service. Scores only: no balls, predictions or chat. */
export interface RealTeam {
  name: string;
  code: string;
  score: string | null;
  overs: string | null;
}
export interface RealMatch {
  id: string;
  state: "live" | "upcoming" | "finished";
  startsAt: number;
  format: string;
  series: string | null;
  note: string | null;
  teams: RealTeam[];
}
export interface RealScores {
  on: boolean;
  matches: RealMatch[];
  ageSeconds: number | null;
  stale: boolean;
  source: { name: string; url: string };
}

export interface User {
  id: string;
  email: string | null;
  name: string;
  role: "fan" | "admin";
  guest: boolean;
}
export interface Session {
  token: string;
  user: User;
}
export interface Prediction {
  id: number;
  round: number;
  innings: number;
  over: number;
  bucket: Bucket;
  status: "open" | "settled" | "void";
  points: number;
  runs: number | null;
  /** What the model said about the same over. Null for predictions from before there was one. */ model: Bucket | null;
  modelPoints: number;
}
/** A fan against the model, on the overs that both predicted. */
export interface Versus {
  overs: number;
  you: number;
  model: number;
}
/** How the model has done in the match being played. */
export interface ModelRecord {
  played: number;
  correct: number;
  points: number;
}
export interface Standing {
  rank: number;
  userId: string;
  name: string;
  points: number;
  played: number;
  correct: number;
  accuracy: number;
  streak: number;
}
export interface ChatMessage {
  id: number;
  userId: string;
  name: string;
  text: string;
  at: number;
  room: string | null;
}
export interface Room {
  code: string;
  name: string;
  matchId: string;
  members: number;
}
export interface Answer {
  answer: string;
  answered: boolean;
  facts: string[];
  source: "ai" | "rules";
  asOf: { seq: number; over: string | null };
}
export interface Settled {
  type: "settled";
  round: number;
  innings: number;
  over: number;
  runs: number;
  bucket: Bucket;
  model?: ModelRecord;
  leaderboard: Standing[];
}

export type ServerEvent =
  | Ball
  | Settled
  | { type: "bye" }
  | {
      type: "hello";
      matchId: string;
      since: number;
      lastSeq: number;
      firstStoredSeq: number;
      serverTime: number;
      build?: string;
    }
  | { type: "commentary"; lines: { seq: number; text: string; source: "ai" | "rules" }[] }
  | { type: "chat"; message: ChatMessage }
  | { type: "chat_removed"; id: number }
  | { type: "summary"; summary: InningsSummary }
  | { type: "viewers"; count: number }
  | { type: "pong"; t: number | null; serverTime: number }
  | { type: "error"; message: string };

/** What one server says about itself, since it started. */
export interface Status {
  startedAt: number;
  balls: number;
  fans: number;
  commentary: {
    shown: number;
    refused: number;
    overruled: { ball: string; line: string; why: string; at: number }[];
  };
  models: { name: string; good: number; failed: number; seconds: number | null; resting: boolean }[];
}
