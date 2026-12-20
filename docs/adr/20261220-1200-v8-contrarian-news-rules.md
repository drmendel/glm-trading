# v8: buy on bad news, sell after two good-news weeks

## Context

The v7 price rules held COKE with 16 % of the account on average and sold it 7 times just before it rose. The idea behind v8: COKE is a good company, so bad news is a chance to buy and a run of good news a chance to sell.

## Decision

- **R1 buy:** the week's NEW, non-REPEAT facts are more often negative than positive. Hold the stock with the whole account.
- **R2 sell:** two good-news weeks in a row. Weeks without news are skipped; bad news restarts the count.
- **R3 severe veto:** the unchanged second prompt reports a severe threat (YES, confidence at least 0.6, a NEW fact cited). No position.
- **R4 NO_TRADE:** unusable input, as before.
- Prompts are unchanged and stay frozen: the first one already labels each fact positive, negative or neutral.
- The v7 rules stay runnable with `--strategy trend`, as the comparison.

## How the rule was fixed

The definition and one alternative exit (sell two weeks after good news arrives) were written down after counting good and bad weeks and before computing any return. It was still written after v7 had been run on COKE over the same period, so the COKE result is not a blind test. KO, PEP and KDP, July 2024 to December 2025, were added as further tests because the frozen prompts had never been run there.

`research/news_rule_variants.py` reports other readings of the rule. They measure how stable the result is; none was chosen for its return.

## Consequences

- The LLM now decides the trades instead of only blocking them.
- Price indicators no longer trigger orders. They are context for the second prompt.
- There is no price stop: a position stays open however far the stock falls, unless R3 or R2 ends it.

## Result

COKE +7.4 % against +38.9 % for buy-and-hold and +6.6 % for T-bills; KO +8.9 %, PEP +6.6 % (never bought), KDP +4.9 %. The price rose during 3 of 6 positions. The rule was not changed after these results.
