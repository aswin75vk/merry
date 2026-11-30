# Merry Crate v15.2 — Smart Follow-ups: Test Report

Run against isolated temporary copies of the bundled database (the shipped `merry_crate.db` is never opened by the tests).

| Suite | Command | Result |
|---|---|---|
| Smart Follow-ups (new) | `python test_v15_2_followups.py` | **52 tests, 52 passed, 0 failed, 0 skipped** |
| Existing regression (Stage 1 CRM, Stage 1.5 giveaway, Christmas Pass, public order flow, backup/restore) | `python test_v15_crm.py` | **38 tests, 38 passed, 0 failed** |
| Python syntax (`server.py followups.py crm.py messaging.py` + both test files) | inside test 52 | passed |
| JavaScript syntax (all inline scripts of `static/owner.html`, `node --check`, Node v22) | inside test 52 | passed |
| **Total** | | **90 tests, 90 passed** |

## What was NOT tested (no fake claims)
- **No real browser test was run.** The owner screens were syntax-checked with Node only; rendering, pop-up behaviour and button flows in Chrome/Safari/Firefox have not been exercised. Please click through them before relying on them.
- No real WhatsApp was opened. Link generation is tested as a string; opening it is a browser/phone action.
- The 15-minute background thread was not left running for hours. Scheduling logic is tested by calling `prepare()` with controlled clocks (including start-up, repeat runs, restart simulation); thread timing itself is a simple sleep loop.
- Live WhatsApp Business API / SMS paths are untouched and untested here (existing behaviour).

## Requirement-to-test map (spec section 13)
| # | Required test | Covered by |
|---|---|---|
| 1 | Stage 1 CRM regression | `test_v15_crm.py` 01–26 |
| 2 | Stage 1.5 giveaway regression | `test_v15_crm.py` 27–37 |
| 3 | Christmas Pass / public order flows | `test_v15_crm.py` 38, 15 |
| 4 | Birthday reminders | 01 |
| 5 | Anniversary reminders | 02 |
| 6 | Purchase follow-ups | 04, 05, 06 |
| 7 | 60/90-day inactivity | 07 |
| 8 | New enquiry follow-up | 10, 11, 13 |
| 9 | Lead conversion stops sequence | 12, 13 |
| 10 | Order collection reminder | 15, 16 |
| 11 | Completed-order review request | 04, 17 |
| 12 | Review stops reminders | 17 |
| 13 | Reward reminder | 19 |
| 14 | Marketing opt-in enforced | 20, 21 |
| 15 | Giveaway mandatory consent ≠ marketing consent | 14 |
| 16 | Opted-out excluded | 20, 21, 22 |
| 17 | Duplicate prevention across runs | 03, 25 |
| 18 | Multi-segment protection | 26, 27 |
| 19 | New purchase suppresses inactivity | 08, 09 |
| 20 | Personalisation / missing data | 29, 30 |
| 21 | WhatsApp link generation | 31 |
| 22 | Sequential queue | 32 |
| 23 | Owner-confirmed send recorded | 32 |
| 24 | Opened draft not marked sent | 32 |
| 25 | Skip / failure | 33 |
| 26 | Queue survives restart | 34 |
| 27 | Upcoming data | 37 |
| 28 | History data | 38 |
| 29 | Daily limit | 28, 40 |
| 30 | Quiet hours / timezone | 35 |
| 31 | Owner authentication | 46, 47 |
| 32 | Backup & restore | 49 |
| 33 | Existing workflows intact | 50, 51 + `test_v15_crm.py` |
| 34 | Giveaway registration & draw intact | `test_v15_crm.py` 28–36 |

## Full list of new tests
- 01. birthday reminder 7 days before and wish on day
- 02. anniversary reminder and wish and other occasion
- 03. no invented occasion dates and no duplicates for same occasion
- 04. first purchase thanks and review request are consolidated
- 05. seven day followup for first time buyers only
- 06. repeat reminders 30 day and 15 day rules
- 07. inactivity 60 and 90 day detection
- 08. new purchase suppresses outdated inactivity message
- 09. order in progress blocks reactivation
- 10. new enquiry followup and owner attention
- 11. followup sequence 1 3 7 days and stops
- 12. lead conversion stops further followups
- 13. corporate enquiry followup awaiting response
- 14. giveaway participant needs separate marketing opt in
- 15. order collection ready and not collected reminders
- 16. cancelled or collected orders cancel pending reminders
- 17. review request stops after review and reminder logic
- 18. negative review creates owner attention not promotion
- 19. reward earned expiring and coupon exclusion
- 20. marketing opt in enforced and opted out excluded
- 21. withdrawn consent cancels pending marketing
- 22. service message without consent or with opt out is flagged not prepared
- 23. consent correction requires reason and writes audit
- 24. existing consent never silently changed by scheduler
- 25. repeated scheduler runs are idempotent
- 26. multiple segments send at most one promotional message per day
- 27. order service messages take priority over marketing
- 28. daily promotional limit
- 29. personalisation and missing data handling
- 30. owner template edits validated and applied
- 31. whatsapp link generation
- 32. queue is sequential and opened is not sent
- 33. skip failure retry and pause resume
- 34. queue progress survives restart
- 35. quiet hours and business timezone
- 36. today screen data groups counts and default screen
- 37. upcoming screen data
- 38. history screen filters and no delivery claims
- 39. festival calendar custom festival and owner approval
- 40. festival audience paced by daily limit
- 41. settings validation pause category and disable
- 42. minimal frequency profile is quieter
- 43. demo rows invalid data and missing phone are safe
- 44. stale messages expire and rows are never scheduled in the past
- 45. edit message before sending
- 46. all management endpoints require owner authentication
- 47. public endpoints do not expose followup data or phones
- 48. no unofficial whatsapp automation in code
- 49. backup and restore include followup data and remap relationships
- 50. additive migration preserves existing data and is repeatable
- 51. existing owner endpoints still work alongside followups
- 52. python and javascript syntax
