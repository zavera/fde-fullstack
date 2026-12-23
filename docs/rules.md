# Matching, pricing and priority rules (applied by code, not the model)

```
match(line):
    if RL number written:            exact catalog lookup                    conf 0.99
    elif competitor number:
        hits = cross_reference rows (exact; wildcard * ? or partial = pattern)
        one hit:                     use it (0.97; 0.75 if the row has a note)
        many hits:                   no pick, at most 5 candidates, review
        no hit:                      description match, confidence capped 0.75, flag
    else:                            description match against products.csv
        clear winner -> use it;  tie or weak -> at most 5 candidates, review
    discontinued part with replaced_by -> suggest replacement, review
    zero matches -> line is reported as written, no part, no price

price(line):                                   # only when a part is assigned
    unit_price = products.csv list_price       # never guessed
    unit_price *= 1 - discount_by_tier[tier]   # config.json stub: contract 0.02
    qty = stated quantity, else 1
    total = unit_price * qty                   # none if stated unit != catalog unit

priority (lowest key first):
    (not urgent, due date, not contract, arrival date)
    urgent = reviewer flag, else words like asap / urgent / rush / emergency
    missing dates sort last within their level
```
