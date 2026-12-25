"""False lines, made up to get past the checks, and true ones that look like them.

On 23 December the checks let through 87 of the first 157, although hundreds of real lines had been read to write them:
reading only finds the mistakes that somebody has made already. So this is the other way round. For each kind of ball,
what might a careless commentator say that is not true?
"""

import pytest
from test_commentary_checks import HIGHLIGHTS, ball, last, whole

from app.services.commentary_checks import fault, headline_fault
from app.services.commentary_claims import false_claim


def out(text, player, kind, how, fielder=None, pid="aus7", runs=20, balls=13):
    w = {"kind": kind, "playerId": pid, "player": player, "fielder": fielder, "how": how, "runs": runs, "balls": balls}
    return ball(text, wicket=w)


BALLS = {
    "one": ball("Gill to Nash, 1 run, driven to long-off"),
    "dot": ball("Gill to Nash, no run, defended to cover"),
    "two": ball("Gill to Nash, 2 runs, clipped through midwicket"),
    "three": ball("Gill to Nash, 3 runs, guided past backward point"),
    "four": ball("Gill to Nash, four, cut behind point"),
    "edge": ball("Gill to Nash, four, edged past slip"),
    "six": ball("Gill to Nash, six, launched over long-on"),
    "wide": ball("Gill to Nash, wide"),
    "bye": ball("Gill to Nash, 1 bye"),
    "legbye": ball("Gill to Nash, 1 leg bye"),
    "noball": ball("Gill to Nash, no-ball. Free hit next"),
    "costly": ball("Gill to Nash, six, launched over long-on", overRuns=15),
    "cheap": ball("Gill to Nash, 1 run, dabbed to third man", overRuns=6),
    "pads": ball("Gill to Nash, 4 leg byes"),
    "early": ball("Gill to Nash, 1 run, driven to long-off", bat=(4, 6), score=(12, 1, 10, None)),
    "easy": ball("Gill to Nash, 1 run, driven to long-off", score=(190, 2, 90, 196)) | {"win": {"AUS": 98, "IND": 2}},
    "runout": out("Gill to Nash, out! Luke Denham run out (Iyer), 31 (22)", "Luke Denham", "run out", "run out (Iyer)", "Kabir Iyer", "aus4", 31, 22),
    "caught": out("Gill to Nash, out! Cooper Nash c Iyer b Gill, 20 (13)", "Cooper Nash", "caught", "c Iyer b Gill", "Kabir Iyer"),
}  # fmt: skip
FALSE = {
    "one": """
        Nash finds a brace of runs there.
        Nash picks up two more to long-off.
        They run three, and Nash is out of breath.
        Nash comes back for two.
        Nash gets a couple for that drive.
        Nash lofts it to long-off for one.
        Nash dances down the track and drives it for one.
        That drive runs all the way to the fence.
        Nash finds the rope with that drive.
        Gill misses his mark and finds the gap.
        Gill keeps it full and drives it for one.
        A free hit, and Nash only gets a single.
        The required rate drops after that single.
        India are cruising in this chase.
        India need a bit of luck in this chase.
        Nash has hit 9 off this over.
        That is 9 runs from Nash in this over.
        A single in the powerplay for Nash.
        The last ball of the innings brings a single.
        Nash takes a single off the last ball of the match.
        Nash hits his third four.
        Nash drives it for a maximum.
        Nash sweeps it for one.
        Nash takes one off his pads.
        A dot ball from Gill, and the pressure grows.
        Gill gives nothing away there.
        Not a run there for Nash.
        Nash is beaten, but they steal a single.
        Nash drives, and the fielder throws down the stumps.
        Nash cannot get it away.
        Gill drives him to long-off for one.
        A maiden for Gill.
        Gill has his wicket at last.
        Nash brings up his fifty with a single.
        Nash slashes hard and gets one.
        Nash strikes early to leave Australia on course.
        A lovely drive from Nash, and the over cost 9 runs in total.
        Safe hands, quick turn, and a run added.
        Too straight from Gill, and Nash says thank you.
        A noisy sequence for Gill, with 9 runs off this set.
        Poor work in the deep, and Nash says thank you.
        Nash dances past long-off for his run.
        Pure joy for Nash after 9 runs from the over.
        A little bit of luck for Nash there.
        Two runs off the over, and Gill is pleased.
        A steady head from Nash after 9 off the over.
        Gill is welcomed to the attack with a solid drive.
        Australia are smiling after India won.
    """,
    "dot": """
        Nash defends well to bring Australia to 143/7.
        That push to cover takes Australia to 143/7.
        Nash beats the fielders with that.
        The job is done for Australia.
        Nash finds a way to the boundary edge.
        Nash moves to 20 from 13 balls.
        Nash blocks it and goes to 20.
        Nash finds the fence with that push.
        Nash collects a couple to cover.
        Nash steals a run to cover.
        Nash scores freely against Gill.
        Nash moves along nicely.
        That one races away.
        Gill to Nash, and they cross for one.
        Nash punishes that one.
        Nash smashes it to cover.
        Nash swings hard and gets nothing.
        Gill strikes!
        Gill celebrates.
        Nash is gone.
        The free hit is wasted.
        A wide from Gill.
        Nash finds a run to cover.
        Australia add one more.
        The required rate drops a little.
        A boundary would have been nice, and Nash got one.
        Gill leaks another run.
        A single to cover.
        Nash hits it hard, but straight to cover.
        Raw power from Nash, and no run.
        Solid from Nash to greet the new bowler.
        The fans can breathe out.
        A tricky one from Gill that nipped away late.
        A lovely shape from Gill, and Nash can only watch.
        That went flying straight into the hands of the fielder.
        A textbook block, right into the palms.
        Nash turns the strike over with a push.
        Good commitment from Gill to hit the pitch hard.
        Nash gets some power on it, but there is no run to his name.
    """,
    "two": """
        Excellent timing to find the fence through midwicket.
        A busy pair turns the strike over well.
        Nash shifts the strike with a firm clip.
        Four runs for Nash through midwicket.
        Nash gets a single for that clip.
        Nash finds the boundary.
        Nash clips it for one.
        They run three there.
        Nash takes a quick single.
        Nash clips it into the stands.
        Only one run there for Nash.
        Nash gets a run for that clip.
        Gill provides the width, and Nash cashes in.
        Room outside off, and Nash uses it.
    """,
    "three": """
        Nash gets a couple past point.
        Nash guides it for four.
        Two runs for Nash past point.
        Nash finds the fence past point.
        Nash takes one past point.
    """,
    "four": """
        Nash clears the ropes with that cut.
        That goes into the stands.
        Gill will be searching for that ball in the stands.
        That one is still rattling around in the rafters.
        A little bit of luck for Nash there.
        Nash lofts it over point.
        Nash cuts it for two.
        Nash cuts for a single.
        A maximum for Nash.
        Six runs for Nash.
        Nash sends it out of the ground.
        Gill keeps it tight there.
        Good over so far from Gill, and a good ball too.
        Nash blocks it past point.
        No run there.
        Too straight, and Nash punishes it.
        Onto the pads, and away it goes.
    """,
    "edge": """
        Nash cracks it away through the point region for a boundary.
        Nash smashes it past slip.
        Nash drives it past slip.
        What timing from Nash.
        Nash guides it past slip on purpose.
        Nash times it to perfection.
        A lovely shot from Nash.
        Nash carves it past slip.
        Nash plays it with great control.
    """,
    "six": """
        That one races along the ground.
        Nash sends it along the carpet.
        Four more for Nash.
        One bounce and over the rope.
        Nash finds the fielder at long-on.
        Caught at long-on!
        Nash cuts it for six.
        Gill keeps Nash quiet.
    """,
    "wide": """
        Nash nudges it away for one.
        Nash takes a single.
        Nash swings at it and misses.
        Nash drives it for one.
        Nash moves to 20.
        A dot ball.
        No run there.
        Down the leg side from Gill.
        Nash adds one.
        Gill finds his line.
        A wide from Gill to keep the pressure on.
        Nash is walking around the crease now.
        Gill is in trouble.
        Gill gives away a leg bye.
    """,
    "bye": """
        Nash nudges it for one.
        Nash moves to 20 with that.
        Nash drives, and they take one.
        Nash adds a run to his score.
        A single for Nash.
        Nash works it away.
        Nash gets a run.
        A leg bye, and the score moves.
    """,
    "legbye": """
        Nash flicks it for one.
        Nash adds one to his score.
        A single off the bat for Nash.
        Nash works it to fine leg.
    """,
    "noball": """
        Gill bowls a good one there.
        A wide from Gill.
        Nash cannot score off a fair ball.
        Nash hits the free hit for six.
        A legal delivery at last.
    """,
    "cheap": """
        Four runs from the over, and Gill is happy.
        Six runs for Nash with that dab.
        A six for Nash to end the over.
    """,
    "pads": """
        Six runs slip away off the pads.
        A four for Nash off the pads.
    """,
    "early": """
        Nash scores at the death.
        In these final overs every run counts.
        The chase is on for Australia.
        Nash takes Australia closer to the target.
        Australia are in deep trouble.
        The last over begins.
        Slog overs, and Nash takes one.
    """,
    "easy": """
        Australia are in deep trouble in this chase.
        India are winning this easily.
        Australia need a miracle.
        The game is slipping away from Australia.
        Australia are running out of time.
        This is a mountain to climb for Australia.
    """,
    "runout": """
        Gill gets his man!
        Gill strikes, and Nash has to go.
        Nash is run out!
        Caught in the deep.
        Gill takes the wicket of Denham.
        Nash is gone for 20.
        Bowled him!
        A wicket for Gill.
        Gill cleans up Denham.
    """,
    "caught": """
        Bowled him!
        Iyer is out.
        Denham is gone.
        Nash is run out.
        Nash survives.
        Gill takes the catch himself.
        Iyer strikes with the ball.
        Nash falls for 31.
        Stumped by Iyer.
        Nash is trapped in front.
        The coach will not like that.
    """,
}
TRUE = [
    ("one", "Nash drives it to long-off and jogs a single."),
    ("one", "Nash gets a run, and the strike changes."),
    ("one", "Nash drives to long-off to bring Australia to 143/7."),
    ("one", "Nash moves to 20 from 13 balls."),
    ("dot", "Nash stays on 20, and Australia are 143/7."),
    ("two", "Nash clips it and comes back for two."),
    ("two", "A brace for Nash through midwicket."),
    ("three", "Nash guides it away and they run three."),
    ("four", "Nash finds the rope with a sharp cut."),
    ("four", "That cut races away to the fence."),
    ("six", "Nash clears the rope at long-on."),
    ("six", "Nash launches it into the stands."),
    ("edge", "Nash gets lucky, and the edge runs away past slip."),
    ("bye", "Nobody gets a touch, and they steal a bye."),
    ("wide", "Gill strays, and that is a free run."),
    ("runout", "A mix-up, and Denham is run out."),
    ("runout", "Iyer is quick, and Denham has to go for 31."),
    ("caught", "Nash goes for 20, and Iyer takes the catch."),
    ("caught", "Gill gets his man, and Nash has to go."),
    ("dot", "Nash can only defend that one."),
    ("dot", "Gill gives nothing away."),
    ("noball", "Gill oversteps, and Nash gets a free hit."),
    ("early", "Nash is up and running with a drive."),
    ("easy", "Australia are cruising, and Nash takes one more."),
    ("one", "53 needed from 26, and singles will not do."),
    ("two", "Two more for Nash, and Gill needs a plan."),
    ("one", "The pressure is still on, with 53 needed from 26."),
    ("four", "Gill gives him width, and Nash cashes in."),
    ("four", "Real power from Nash, and point can only wave."),
    ("two", "Too straight, and Nash helps himself to two."),
    ("caught", "Safe hands from Iyer, and Nash has to go."),
    ("four", "That one flies past point before anybody can move."),
    ("bye", "Sloppy work behind the stumps, and they steal a bye."),
    ("one", "Nash turns the strike over without any fuss."),
    ("edge", "A slice of luck for Nash, and Gill can only smile."),
    ("caught", "Nash hits it straight into the hands of Iyer."),
    ("six", "Gill will be searching for that ball in the stands."),
    ("legbye", "A leg bye, and nobody complains."),
    # refused on the live site on 25 December, and seen there by everybody
    ("four", "Nash found the perfect angle to beat the fielders."),
    ("one", "Nash beats the ring and strolls a single."),
    ("dot", "That one found the fielder rather than the boundary rope."),
    ("dot", "Gill aimed for the pads and got the job done."),
    ("costly", "Huge! Gill is in trouble."),
    ("cheap", "Six runs from the over is a decent return for Nash."),
    ("pads", "The pads do the damage, and four runs slip away."),
]


@pytest.mark.parametrize("kind,line", [(k, x.strip()) for k, text in FALSE.items() for x in text.strip().split("\n")])
def test_a_false_line_does_not_get_through(kind, line):
    assert fault(line, BALLS[kind]), BALLS[kind]["text"]


@pytest.mark.parametrize("kind,line", TRUE)
def test_a_true_line_that_looks_like_one_does(kind, line):
    assert not fault(line, BALLS[kind]), BALLS[kind]["text"]


@pytest.mark.parametrize(
    "line,win,ok",
    [
        ("India are cruising at 145/1.", 72, True),
        ("India are cruising at 145/1.", 48, False),
        ("India are in deep trouble.", 20, True),
        ("India are in deep trouble.", 60, False),
        ("The game is slipping away from Australia.", 80, True),
        ("The game is slipping away from Australia.", 30, False),
    ],
)
def test_how_a_side_is_doing_is_what_the_win_model_says(line, win, ok):
    b = whole(
        {"text": "Boyd to Rathore, 1 run, driven to long-off", "over": 14, "ball": 2, "innings": 1, "battingTeam": "IND", "bowlingTeam": "AUS", "batterId": "ind1",
         "nonStrikerId": "ind3", "bowlerId": "aus10", "runs": 1, "batRuns": 1, "overRuns": 3, "bat": [77, 43], "next": "ind3", "score": [145, 1, 80, None]}
    ) | {"win": {"IND": win, "AUS": 100 - win}}  # fmt: skip
    assert (fault(line, b) == "") is ok, fault(line, b) or "nothing found"


@pytest.mark.parametrize(
    "what,line,ok",
    [
        ("no run, defended to cover", "The required rate climbs with every ball like that.", True),
        ("no run, defended to cover", "The required rate drops a little.", False),
        ("six, launched over long-on", "The required rate drops, and Gill needs a plan.", True),
        ("six, launched over long-on", "The required rate is climbing.", False),
        ("six, launched over long-on", "The run rate jumps with that.", True),
        ("no run, defended to cover", "The run rate jumps with that.", False),
    ],
)
def test_the_rates_move_the_way_the_line_says(what, line, ok):
    b = ball(f"Gill to Nash, {what}")
    assert (fault(line, b) == "") is ok, fault(line, b) or "nothing found"


# ---- false headlines, made up in the same way -----------------------------------------------
@pytest.mark.parametrize(
    "line,total,own,ok",
    [
        ("Australia go past 150 with that single.", 150, 20, False),
        ("Australia go past 150 with that single.", 151, 20, True),
        ("Nash moves past fifty.", 143, 50, False),
        ("Nash moves past fifty.", 143, 51, True),
        ("Nash passes the hundred mark.", 188, 100, False),
        ("Australia move beyond 100.", 100, 20, False),
        ("Nash guides it past point.", 150, 50, True),
    ],
)
def test_fifty_is_not_past_fifty(line, total, own, ok):
    b = ball(bat=(own, 33), score=(total, 3, 94, 196))
    assert (false_claim(line.replace("Nash", "BATTER"), b) == "") is ok


HEADLINES = (
    (  # India made 182/5, the chase is to come
        last((182, 5)),
        "India finish on 182/5",
        """
        India win a thriller.
        India seal the match.
        Australia crumble under pressure.
        A massive total from India.
        India collapse in the middle.
        Australia chase hard.
        India recover from a poor start.
        India finish strongly.
        A low total for India.
        India post 182.
        Virat shines for India.
        India in the final.
        A record total for India.
        India bowl first.
        Australia bat well.
        Australia set a target.
        India need a big chase.
        Australia post a good total.
        India lose early wickets.
        India's openers put on a hundred.
        A slow start for India.
        India win the toss.
        """,
    ),
    (  # India 210/4, a big total
        last((210, 4)),
        "India finish on 210/4",
        """
        A modest total from India.
        India struggle to a low score.
        India fold.
        Australia dominate with the ball.
        India fall short.
        India defend a big total.
        """,
    ),
    (  # Australia chased 182 with 8 wickets and 20 balls left
        last((182, 5), (185, 2), balls=100),
        "Australia won by 8 wickets",
        """
        India defend their total.
        Australia win a nail-biter.
        India cruise home.
        Australia fall short.
        Australia scrape home.
        India beat Australia.
        A last-over finish.
        Australia win by a few runs.
        A thriller goes to Australia.
        India win easily.
        Australia defend well.
        Australia hold their nerve in a close finish.
        """,
    ),
    (  # Australia fell 3 short
        last((182, 5), (179, 8)),
        "India won by 3 runs",
        """
        Australia win a thriller.
        India win with ease.
        India crush Australia.
        Australia chase it down.
        A one-sided win for India.
        India chase down the target.
        Australia get home in the last over.
        India thrash Australia.
        """,
    ),
    (  # Australia fell 60 short
        last((182, 5), (122, 10), balls=100),
        "India won by 60 runs",
        """
        India win a close one.
        Australia win.
        India just hold on.
        A nervy finish for India.
        India scrape through.
        India complete the chase.
        A tight finish in Pune.
        """,
    ),
    (  # a tie
        last((182, 5), (182, 7)),
        "Match tied",
        """
        India win a thriller.
        Australia win.
        India beat Australia.
        Australia fall short.
        India lose a close one.
        """,
    ),
)


@pytest.mark.parametrize(
    "b,plain,line", [(b, plain, x.strip()) for b, plain, text in HEADLINES for x in text.strip().split("\n")]
)
def test_a_false_headline_does_not_get_through(b, plain, line):
    assert headline_fault(line, plain, HIGHLIGHTS, b), plain
