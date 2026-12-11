# How the evacuation simulation works

Everything on this page is **simulated**. It is not a forecast and not a count of lives saved.

## What it runs

`api/sim/evacuation.py` plays one fire night forward from the warning, using the same parts the live system uses:

- **Homes:** about 200 in Oak Creek Canyon (`pocket-fire`), or about 6,000 in North Scottsdale (`scottsdale-fire`). Each one is fictional, with an answer set drawn from `data/personas.json`.
- **Calls:** every home is called at once, and all the answers are in by minute 5.
- **People who can drive themselves** leave for the nearest shelter over the next 20 minutes.
- **People who need a ride:** the product's own planner (`api/dispatch/batch.py`) gives each vehicle a run. Vehicles board riders, drop them at a shelter when the next rider wouldn't fit, and end at a shelter. The planner uses the same travel times and boarding minutes as live dispatch.
- **The fire** spreads from the scenario's ignition point and wind. It is a scenario input, not a prediction.

Nothing is written to the database. Every number is counted from the replay's own timelines, so the map and the counters can't disagree.

## The number on the home page

**Riders out before the fire** is the share of people who needed a ride and reached a shelter before the fire reached their home. The test suite checks that at least 97% of riders, and at least 97% of riders who need a wheelchair, a lift or a stretcher, get out in time (`api/tests/test_evacuation.py`).

## Limits

- The homes, people and vehicles are made up.
- Roads, travel times and boarding times are approximations.
- The fire's spread is chosen for the scenario. A real fire can move faster, jump roads, or block the way out.
- Real people miss calls, change their minds and wait for family. The simulation models some of this, not all.
