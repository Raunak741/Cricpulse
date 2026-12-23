"""Teams for the simulated matches.

Every player is fictional. That is deliberate: a language model that has never
heard of "Arjun Rathore" cannot mix in half-remembered career statistics.

bat: 0-100 batting ability. bowl: 0-100 bowling ability (0 = does not bowl).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Player:
    id: str
    name: str
    role: str
    bat: int
    bowl: int

    @property
    def surname(self) -> str:
        return self.name.split()[-1]


@dataclass(frozen=True)
class Team:
    code: str
    name: str
    players: tuple[Player, ...]

    def player(self, pid: str) -> Player:
        return next(p for p in self.players if p.id == pid)

    @property
    def bowlers(self) -> list[Player]:
        return [p for p in self.players if p.bowl > 0]


def _team(code: str, name: str, rows: list[tuple[str, str, int, int]]) -> Team:
    return Team(
        code,
        name,
        tuple(Player(f"{code.lower()}{i}", n, role, bat, bowl) for i, (n, role, bat, bowl) in enumerate(rows, 1)),
    )


TEAMS: dict[str, Team] = {
    t.code: t
    for t in [
        _team(
            "IND",
            "India",
            [
                ("Arjun Rathore", "batter", 88, 0),
                ("Dev Malhotra", "batter", 82, 0),
                ("Kabir Iyer", "batter", 90, 0),
                ("Rohan Deshpande", "keeper", 80, 0),
                ("Vikram Solanki", "allrounder", 78, 62),
                ("Neil Fernandes", "batter", 74, 0),
                ("Harsh Tiwari", "allrounder", 62, 74),
                ("Imran Qadri", "bowler", 36, 84),
                ("Sahil Bhatt", "bowler", 24, 82),
                ("Jaspreet Gill", "bowler", 18, 90),
                ("Manav Reddy", "bowler", 12, 80),
            ],
        ),
        _team(
            "AUS",
            "Australia",
            [
                ("Jack Whitmore", "batter", 86, 0),
                ("Tom Callahan", "batter", 84, 0),
                ("Ben Hargrave", "batter", 87, 0),
                ("Luke Denham", "allrounder", 79, 60),
                ("Sam Thornbury", "keeper", 77, 0),
                ("Max Ridley", "batter", 76, 0),
                ("Cooper Nash", "allrounder", 64, 72),
                ("Ryan Mercer", "bowler", 34, 86),
                ("Dylan Frost", "bowler", 22, 88),
                ("Angus Boyd", "bowler", 16, 82),
                ("Lewis Pascoe", "bowler", 14, 79),
            ],
        ),
        _team(
            "ENG",
            "England",
            [
                ("Oliver Ashcroft", "batter", 87, 0),
                ("Harry Pemberton", "batter", 85, 0),
                ("George Lockwood", "batter", 81, 0),
                ("James Fairbairn", "keeper", 83, 0),
                ("Theo Winslow", "allrounder", 77, 64),
                ("Freddie Marsh", "batter", 75, 0),
                ("Alfie Crane", "allrounder", 60, 73),
                ("Joe Tattersall", "bowler", 35, 83),
                ("Isaac Holm", "bowler", 26, 81),
                ("Reuben Vance", "bowler", 15, 88),
                ("Charlie Stroud", "bowler", 13, 80),
            ],
        ),
        _team(
            "NZ",
            "New Zealand",
            [
                ("Finn Aldridge", "batter", 85, 0),
                ("Caleb Rutherford", "batter", 80, 0),
                ("Nate Kingsley", "batter", 88, 0),
                ("Mason Tait", "keeper", 78, 0),
                ("Eli Carmody", "allrounder", 76, 66),
                ("Hugo Brandt", "batter", 73, 0),
                ("Toby Lennox", "allrounder", 63, 71),
                ("Zane Hollis", "bowler", 33, 82),
                ("Josh Penrose", "bowler", 23, 85),
                ("Liam Garrick", "bowler", 17, 87),
                ("Otis Wakefield", "bowler", 11, 78),
            ],
        ),
    ]
}


@dataclass(frozen=True)
class Fixture:
    id: str
    home: str
    away: str
    venue: str
    interval: float  # seconds between balls


FIXTURES: tuple[Fixture, ...] = (
    Fixture("demo", "IND", "AUS", "Riverside Oval, Pune", 2.5),
    Fixture("demo-2", "ENG", "NZ", "Harbour Park, Wellington", 5.0),
)
