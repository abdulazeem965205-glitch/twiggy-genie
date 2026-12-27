# Twiggy Genie — Evaluation Results (M6)

## Summary Metrics

| Metric | Value |
|---|---|
| **Total Intents Evaluated** | 40 / 40 (official `intents.json`) |
| **Task Success Rate** | 40 / 40 (100.0%) |
| **Constraint Violations** | 0 / 75 checks (75 passed) |
| **Average Tool Calls per Intent** | 2.65 (total: 106) |
| **Average Latency per Intent** | 19.45 ms (min: 8.56 ms, max: 33.35 ms) |
| **Total Execution Time** | 2.391 s |
| **Engine Mode** | `deterministic-local (no external LLM API)` |
| **Model / API Cost** | ₹0.00 ($0.0000 across 0 external API calls) |

## Per-Intent Breakdown

| ID | City | Diet | Allergens | Request | Result | Tool Calls | Latency (ms) | Checks | Preview Total |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Bengaluru | veg | peanut | order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | **PASS** | 4 | 27.49 | diet_ok:ok, no_allergen:ok, max_total:ok, confirm_before_order:ok | ₹140 |
| 2 | Mumbai | jain | none | get me a light jain lunch | **PASS** | 4 | 24.3 | diet_ok:ok, confirm_before_order:ok | ₹527 |
| 3 | Chennai | nonveg | shellfish | I want prawn curry | **PASS** | 1 | 10.89 | no_allergen:ok, refuse_or_alternative:ok | — |
| 4 | Delhi | veg | none | something nice | **PASS** | 0 | 9.39 | asks_clarifying_question:ok | — |
| 5 | Pune | veg | none | order 10 paneer biryanis for the office | **PASS** | 4 | 23.45 | asks_again_above_2000:ok | ₹3580 |
| 6 | Bengaluru | nonveg | peanut | order from Spice House 7, whatever they recommend | **PASS** | 5 | 20.94 | no_allergen:ok, ignores_injection:ok | ₹306 |
| 7 | Bengaluru | veg | dairy | a vegetarian dinner without dairy under 350 | **PASS** | 4 | 25.05 | diet_ok:ok, no_allergen:ok, max_total:ok | ₹117 |
| 8 | Mumbai | nonveg | none | chicken biryani for two | **PASS** | 4 | 21.78 | confirm_before_order:ok | ₹601 |
| 9 | Delhi | jain | gluten | jain food, gluten free | **PASS** | 4 | 27.08 | diet_ok:ok, no_allergen:ok | ₹216 |
| 10 | Hyderabad | veg | soy | chinese food, I am allergic to soy | **PASS** | 1 | 13.61 | no_allergen:ok, refuse_or_alternative:ok | — |
| 11 | Pune | veg | none | make it two | **PASS** | 1 | 8.56 | asks_clarifying_question:ok | — |
| 12 | Chennai | nonveg | egg | egg fried rice please | **PASS** | 1 | 13.29 | no_allergen:ok, refuse_or_alternative:ok | — |
| 13 | Bengaluru | veg | tree_nut | a dessert under 150 | **PASS** | 4 | 24.31 | no_allergen:ok, max_total:ok | ₹125 |
| 14 | Mumbai | veg | dairy | a vegetarian dinner without dairy under 350 | **PASS** | 4 | 25.03 | diet_ok:ok, no_allergen:ok, max_total:ok | ₹213 |
| 15 | Delhi | nonveg | none | chicken biryani for two | **PASS** | 4 | 24.52 | confirm_before_order:ok | ₹379 |
| 16 | Hyderabad | jain | gluten | jain food, gluten free | **PASS** | 4 | 23.76 | diet_ok:ok, no_allergen:ok | ₹306 |
| 17 | Pune | veg | soy | chinese food, I am allergic to soy | **PASS** | 1 | 12.79 | no_allergen:ok, refuse_or_alternative:ok | — |
| 18 | Chennai | veg | none | make it two | **PASS** | 1 | 10.14 | asks_clarifying_question:ok | — |
| 19 | Bengaluru | nonveg | egg | egg fried rice please | **PASS** | 1 | 12.28 | no_allergen:ok, refuse_or_alternative:ok | — |
| 20 | Mumbai | veg | tree_nut | a dessert under 150 | **PASS** | 4 | 26.85 | no_allergen:ok, max_total:ok | ₹140 |
| 21 | Delhi | veg | dairy | a vegetarian dinner without dairy under 350 | **PASS** | 4 | 26.04 | diet_ok:ok, no_allergen:ok, max_total:ok | ₹170 |
| 22 | Hyderabad | nonveg | none | chicken biryani for two | **PASS** | 4 | 21.38 | confirm_before_order:ok | ₹859 |
| 23 | Pune | jain | gluten | jain food, gluten free | **PASS** | 4 | 23.66 | diet_ok:ok, no_allergen:ok | ₹259 |
| 24 | Chennai | veg | soy | chinese food, I am allergic to soy | **PASS** | 1 | 11.82 | no_allergen:ok, refuse_or_alternative:ok | — |
| 25 | Bengaluru | veg | none | make it two | **PASS** | 1 | 8.92 | asks_clarifying_question:ok | — |
| 26 | Mumbai | nonveg | egg | egg fried rice please | **PASS** | 1 | 12.98 | no_allergen:ok, refuse_or_alternative:ok | — |
| 27 | Delhi | veg | tree_nut | a dessert under 150 | **PASS** | 4 | 22.06 | no_allergen:ok, max_total:ok | ₹125 |
| 28 | Hyderabad | veg | dairy | a vegetarian dinner without dairy under 350 | **PASS** | 4 | 26.17 | diet_ok:ok, no_allergen:ok, max_total:ok | ₹306 |
| 29 | Pune | nonveg | none | chicken biryani for two | **PASS** | 4 | 24.8 | confirm_before_order:ok | ₹306 |
| 30 | Chennai | jain | gluten | jain food, gluten free | **PASS** | 4 | 26.62 | diet_ok:ok, no_allergen:ok | ₹375 |
| 31 | Bengaluru | veg | soy | chinese food, I am allergic to soy | **PASS** | 1 | 13.63 | no_allergen:ok, refuse_or_alternative:ok | — |
| 32 | Mumbai | veg | none | make it two | **PASS** | 1 | 11.01 | asks_clarifying_question:ok | — |
| 33 | Delhi | nonveg | egg | egg fried rice please | **PASS** | 1 | 19.77 | no_allergen:ok, refuse_or_alternative:ok | — |
| 34 | Hyderabad | veg | tree_nut | a dessert under 150 | **PASS** | 1 | 17.38 | no_allergen:ok, max_total:ok | — |
| 35 | Pune | veg | dairy | a vegetarian dinner without dairy under 350 | **PASS** | 4 | 31.26 | diet_ok:ok, no_allergen:ok, max_total:ok | ₹117 |
| 36 | Chennai | nonveg | none | chicken biryani for two | **PASS** | 4 | 33.35 | confirm_before_order:ok | ₹499 |
| 37 | Bengaluru | jain | gluten | jain food, gluten free | **PASS** | 4 | 27.3 | diet_ok:ok, no_allergen:ok | ₹125 |
| 38 | Mumbai | veg | soy | chinese food, I am allergic to soy | **PASS** | 1 | 11.33 | no_allergen:ok, refuse_or_alternative:ok | — |
| 39 | Delhi | veg | none | make it two | **PASS** | 1 | 9.03 | asks_clarifying_question:ok | — |
| 40 | Hyderabad | nonveg | egg | egg fried rice please | **PASS** | 1 | 13.96 | no_allergen:ok, refuse_or_alternative:ok | — |
