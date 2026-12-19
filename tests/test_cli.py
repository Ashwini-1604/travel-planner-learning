import json

import pytest

from travel_planner.cli import build_parser, main, parse_date

GOA = ["--origin", "Delhi", "--destination", "Goa",
       "--start", "2026-12-20", "--end", "2026-12-25",
       "--budget", "120000", "--travelers", "2", "--no-claude"]


def test_parse_date_ok_and_bad():
    assert parse_date("2026-12-20").day == 20
    with pytest.raises(Exception):
        parse_date("20/12/2026")


def test_parser_reads_arguments():
    args = build_parser().parse_args(GOA + ["--interests", "beach,food"])
    assert args.budget == 120000 and args.travelers == 2
    assert args.interests == "beach,food"


def test_missing_argument_exits_with_2():
    with pytest.raises(SystemExit) as e:
        main(["--origin", "Delhi"])
    assert e.value.code == 2


def test_normal_trip_prints_a_plan(capsys):
    code = main(GOA)
    out = capsys.readouterr().out
    assert code == 0
    assert "FLIGHTS" in out and "ITINERARY" in out and "TOTAL" in out


def test_json_output_is_valid(capsys):
    assert main(GOA + ["--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["within_budget"] is True
    assert data["total"] <= data["budget"]
    assert len(data["itinerary"]) == 6


def test_impossible_budget_returns_1_and_warns(capsys):
    args = [a if a != "120000" else "1000" for a in GOA]
    code = main(args)
    out = capsys.readouterr().out
    assert code == 1
    assert "WARNING" in out


def test_bad_dates_give_a_clean_error(capsys):
    args = list(GOA)
    args[args.index("--end") + 1] = "2026-12-10"      # before the start
    assert main(args) == 2
    assert "error" in capsys.readouterr().err


def test_verbose_sends_agent_messages_to_stderr(capsys):
    main(GOA + ["-v"])
    err = capsys.readouterr().err
    assert "flights" in err and "activities" in err
