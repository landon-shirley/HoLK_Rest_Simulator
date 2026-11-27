# Phase 1B menu intake (D68)

The menu of A Night on the Moors, a fictional restaurant written for this
project (~40 items, to be drafted), plus the 10 Phase 1A dishes, becomes the
Phase 1B menu. Claude drafts the menu, maps it into the fields below,
proposes what is missing (marked *proposed*), and Landon approves each table
before it goes into config.

## Per dish

| Field | Example (Phase 1A) | Source |
| --- | --- | --- |
| Name, course (starter / entree / dessert / side) | Filet mignon, entree | Menu |
| Price | $48 | Menu |
| Ingredients listed on the menu | tenderloin, potatoes, herbs | Menu |
| Per-plate quantity of each ingredient | tenderloin 0.5 lb | Proposed, Landon approves |
| Role of each ingredient: main, side (D60), garnish (D53) or staple (D59) | herbs = garnish | Proposed, Landon approves |
| Lunch share and dinner share of the course | 18% / 22% | Landon's sense of sales; proposed if unknown |
| Substitution group (what guests switch to when it is 86'd) | Red meat | Landon |

## Per ingredient

| Field | Example | Source |
| --- | --- | --- |
| Unit, cost per unit | lb, $32.00 | Landon or proposed |
| Shelf life in days, or shelf-stable, or frozen | 7 days | Landon or proposed |
| Vendor | Meat and dry goods | Landon |
| Case size (if case packs are in scope) | 10 lb | Landon |

## Per vendor

Delivery days and time of day, lead time, minimum order, and how reliable
they are (late and short rates). Phase 1A has seafood, produce, and meat and
dry goods (D16, D45, D46, D49).

## Checks Claude runs before proposing config

- Food cost per dish, against the 30-32% target in Calibration.
- Every ingredient is used by at least one dish, and every dish has a vendor
  for each ingredient.
- Shared ingredients: which dishes compete for the same stock.
- Expected use per ingredient per day, for storage capacity and case sizes.
