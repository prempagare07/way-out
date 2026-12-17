# Way Out — Contract

Every part builds against this file. **Changing a field, an endpoint, or an event name?** Open a PR that edits this file first and label it `contract`. Keep old fields working until nothing reads them.

---

## 1. MongoDB collections

DB name = `wayout_${ENV}` (`dev`, `staging`, `prod`). All geometry is GeoJSON. Index `location` with `2dsphere`.

### `households`
```jsonc
{
  "_id": "hh_...",
  "address": "1225 N SR 89A, Sedona, AZ",
  "location": { "type": "Point", "coordinates": [-111.73, 34.93] },
  "zoneId": "zone_oak_creek_14",
  "phone": "+1...",               // E.164; stand-ins use fake numbers. Private: never sent on the wire (§2)
  "language": "en",               // en | es
  "simulated": true,              // simulated household vs real phone
  "personaId": "p01",             // simulated homes only: data/personas.json script + truth
  "record": {                     // written ONLY by the agent (PATCH /households/{id}/record)
    "canLeave": "yes|no|unsure",
    "peopleCount": 2,
    "mobility": "walks|walker|manual_wheelchair|power_wheelchair|bedbound",
    "assistance": "none|one_person|two_person_lift",
    "medical": ["oxygen"],        // oxygen | dialysis | other
    "pets": true,
    "hasCar": false,
    "confidence": { "mobility": 0.9 }
  },
  "corrections": [ { "field": "peopleCount", "from": 1, "to": 2, "at": "..." } ],
  "reach": "not_called|ringing|in_call|answered|retry_2|retry_5|texted|door_check|unreachable",
  "dialAttempts": 2, "lastDialAt": "ISO", "nextAttemptAt": "ISO",   // dialer + reach ladder
  "role": "unknown|needs_ride|can_help|left|stay",   // drives map color
  "safeAt": "<iso>|absent",   // set when a driver drops this household at a shelter (assignment completed)
  "fireArrivalAt": "ISO",         // hazard service
  "deadlineAt": "ISO",            // fireArrivalAt - 10 min
  "doorPriority": 0.0,
  "updatedAt": "ISO",
  // real households registered through accounts (PUT /me/household, POST /households):
  "ownerUserId": "user_...",      // the WorkOS user it belongs to (resident sign-up); one household per user (unique)
  "name": "Rosa",                 // POST /households only (an operator registered it by phone)
  "people": 2,                    // self-reported
  "mobility": ["walks", "manual_wheelchair"],   // self-reported, one entry per person who needs it (record.mobility values)
  "consent": {                    // a real household is dialed only when consent.calls is true; simulated homes are exempt
    "calls": true, "texts": false,
    "at": "ISO", "textVersion": "2026-12-v1",   // the consent wording they agreed to
    "source": "self|operator",    // operator = verbal consent taken on the phone (calls must be true)
    "recordedBy": "user_..."      // operator only
  }
}
```

### `requests` (a ride request; status changes ONLY through `api/requests.py`)
```jsonc
{
  "_id": "rq_...", "householdId": "hh_...",
  "status": "received|approved|driver_accepted|en_route|arrived|closed|reassigning",
  "need": { "seats": 2, "wheelchair": 1, "stretcher": 0, "crew": 2, "lift": true },
  "deadlineAt": "ISO", "priority": 0.0,
  "escalation": null,            // medical | flames | address_unconfirmed | unservable | language
  "dupOf": null,                 // set by dedupe
  "version": 3, "createdAt": "ISO", "updatedAt": "ISO"
}
```

**Legal transitions** (anything else raises an error):
```
received ──approve──► approved ──driver accepts──► driver_accepted ──► en_route ──► arrived ──► closed
   ▲                     │                                │
   └ decline / expire / ─┘                 no route in time / driver cancels
     replaced (silent: rider never heard)                 ▼
                                             reassigning ──new accept──► driver_accepted
```
- Also legal: `driver_accepted → arrived` (driver reaches the door without an `en_route` report).
- **Any open status → `closed`** when no ride is needed any more (resident left on their own, duplicate, dispatcher). Only `POST /requests/{id}/close` takes this exit: it replaces live offers silently and revokes an accepted pickup (the rest of that driver's run stays). The resident is not called. *Added after v0.0 (handoff question 2).*
- Approval **never** triggers a callback. Only `driver_accepted`, `reassigning`, `en_route` (first report, then each ETA change > 3 min), and `arrived` do.
- Ride progress after accept goes through `POST /assignments/{id}/progress`: `en_route` (+`etaMinutes`, repeat to update) → `arrived` ("Picked up") → `completed` (dropped at shelter: request `closed`, assignment `completed`, no callback).

### `vehicles`
```jsonc
{
  "_id": "vh_...", "kind": "agency_van|paratransit|neighbor",
  "driverName": "Luis", "phone": "+1...",   // phone (and phoneKey) private: never sent on the wire (§2)
  "capacity": { "seats": 4, "wheelchair": 1, "stretcher": 0 }, "crew": 2, "lift": true,
  "location": { "type": "Point", "coordinates": [...] }, "heading": 120, "speedMps": 12,
  "status": "idle|offered|on_run|offline",
  "safety": { "state": "ok|check|man_down|sos", "at": "ISO", "location": {...} },
  "simulated": true, "lastSeenAt": "ISO",
  "phoneSeenAt": "ISO",           // driver app open on a phone; stand-in drivers skip it
  "ownerUserId": "user_...",      // optional: the WorkOS user who drives it (the driver owner check, §2 Access)
  "homeAddress": "..."            // approved drivers' cars: the address from their application
}
```
An approved driver application creates one real car per driver: `kind: neighbor`, `simulated: false`, `ownerUserId`, `capacity: {seats, wheelchair: 1|0, stretcher: 0}` from the application, `crew: 1`, `lift: false`, `location` = the application's address, `status: idle`, `consent` copied from the application (kept current by `PUT /me/driver-application/consent`). *Changed: added `consent`.* One real car per driver is enforced by a unique index on `{ownerUserId, simulated}` over real owned cars (`simulated: false`).

### `driverApplications`
```jsonc
{
  "_id": "da_...", "userId": "user_...",
  "name": "Ana Lopez", "phone": "+1...",      // phone private: never sent on the wire
  "seats": 4,                                  // 1–8
  "wheelchair": true,                          // room for one wheelchair
  "address": "...", "location": { "type": "Point", "coordinates": [...] },
  "consent": { "calls": true, "texts": true, "at": "ISO", "textVersion": "2026-12-v1", "source": "self" },
  "status": "pending|approved|rejected",
  "openFor": "user_...",                       // set while pending or approved (unique): one open application per user
  "decidedBy": "user_...", "decidedAt": "ISO", "vehicleId": "vh_...",   // after approve/reject
  "createdAt": "ISO"
}
```

### `assignments` (offers)
```jsonc
{
  "_id": "as_...", "requestId": "rq_...", "vehicleId": "vh_...",
  "planVersion": 12, "stopOrder": 2, "etaMinutes": 7.4,
  "status": "proposed|offered|accepted|declined|expired|replaced|revoked|completed",
  "offeredAt": "ISO", "expiresAt": "ISO", "respondedAt": "ISO",
  "announcedEtaMinutes": 7.0,    // last ETA the resident was told (en_route)
  "announcedEtaSeq": 1,          // en_route announcements so far
  "completedAt": "ISO",
  "late": false                  // solver: no vehicle makes the deadline; still offered
}
```
- **Atomic accept:** `find_one_and_update({_id, status: "offered"}, {$set: {status: "accepted", ...}})`. If it returns `None`, respond `{"result": "changed"}`. Offers expire 2 min after `offeredAt`.
- **Accepted runs are frozen.** New offers only go after a vehicle's last accepted stop.

### `callbacks`
`{ _id, requestId, assignmentId, announcedStatus, etaMinutes, state: queued|placed|played|unanswered|skipped, key }`. Worker fields: `attempts`, `notBefore`, `callId`, `placedAt`, `playedAt`, `via: in_call` (heard on a call already in progress), `reason` (why it was `skipped`: the request moved on, the offer is no longer accepted, or a newer ETA is queued). The call doc of a callback has `direction: callback` and `callbackId`. `key = requestId:assignmentId:announcedStatus` has a **unique index**, so callbacks are idempotent. A real household without `consent.calls: true` gets no callback: none is queued (`auditLog` kind `callback_not_queued`), and one queued before they turned calls off is `skipped` with `reason: "no consent to automated calls"` (a call already in progress may still be told). For `en_route` only, the key ends with the announcement number (`...:en_route:<announcedEtaSeq>`) so each ETA change > 3 min gets its own callback. A counter, not the ETA minute: an ETA going 10 → 14 → 10 would collide with its own first key. `etaMinutes` is the ETA that triggered it; the worker reads the live ETA from the assignment when it dials. *Added after v0.0 (handoff question 1).*

### `calls`
`{ _id, householdId, direction: outbound|inbound|callback, cartesiaCallId, startedAt, endedAt, outcome: answered|no_answer|voicemail|failed, language, turns: [{speaker: agent|resident, text, at, latencyMs, requestStatus, guardBlocked}] }`

### `hazards`
`{ _id, kind: fire|flood|road_blocked, source: firms|spread|photo|manual|sim, geometry, detectedAt, confidence, photoUrl? }`

One more doc, `_id: "fire_run"` (`kind: fire_run`, no geometry): the current fire replay, written by every seed. `{ runId, scenario, ignition (Point), windFromDeg, ignitedAt, replayHours, simulated: true }`. *Changed:* `store` and `detections` are no longer written (older docs may still have them; they're ignored). Its front reaches each simulated home exactly at that home's `fireArrivalAt`. *Added with the fire map.*

### `zones`
`{ _id, name, county, status: ready|set|go|clear, polygon, source: webhook|operator|manual|fire, sourceUrl, updatedBy, updatedAt }`. `source: fire`: the simulated fire moved it (api/hazard/zones.py: zones start READY; SET when the fire first touches the zone's outline, GO when it reaches the zone's first home; forward only, never touches CLEAR; simulated zones only). `source: webhook`: set by `POST /zones/{id}/status` with the internal token; `source: operator` with `updatedBy: <user id>` when a signed-in operator set it (`updatedBy` is null otherwise). *Changed:* was `tinyfish`, which older docs may still carry; the drill and TinyFish watcher fields and `tinyfishUsage` are gone.

### Also
`shelters` (location, capacity), `roadClosures` (LineString, source, at), `auditLog` (kind, message, refs, at), `audit` (who saw or was refused what: userId, role, kind, count, ids (first 100), truncated?, at; see §2 Access; kept 90 days (TTL on `at`), indexed `{userId, at}`), `plans` (version, solver, solveMs, objective, changedOffers; also proposals, unservable, unreachableCommitted, requested), `simControl` (one doc `_id: "sim"`, `standIns: {voice, drivers, approval, fireZones, realCalls}`; `fireZones` and `realCalls` default to on; `realCalls: false` = the dialer and callbacks never ring real phones; written by `/sim/control` and, in every environment, `POST /ops/control`).

---

## 2. HTTP API (FastAPI, prefix none, JSON)

Auth: every route is checked against one table (`ACCESS` in `api/core/access.py`, copied below). Signed-in calls send `Authorization: Bearer <WorkOS access token>`; the role comes from the token (`admin`, `operator`, `driver`, `resident`). The token must be RS256-signed by the WorkOS environment's JWKS for `WORKOS_CLIENT_ID`, with issuer `https://api.workos.com/user_management/<WORKOS_CLIENT_ID>` and a matching `client_id` claim (there is no `aud`); its `role` counts only when its `org_id` is `WORKOS_ORGANIZATION_ID`, otherwise the caller is signed in with no role (only the signed_in routes). The web app gets the token from its AuthKit session and scopes the session to the organization after `POST /me/join`. `/agent/*`, `/persona/*` and webhooks use `Authorization: Bearer $INTERNAL_TOKEN` instead. A missing, malformed or invalid token is `401` (`WWW-Authenticate: Bearer`); a valid token whose role the route doesn't allow is `403`. A route with no row is refused.

### Access

| Rule | Routes |
|---|---|
| public | `GET /health` |
| signed_in (a valid token, even before the user has a role) | `GET /me`, `POST /me/join` |
| `{resident, driver}` (their own data only) | `GET /me/household`, `PUT /me/household`, `POST /me/driver-application`, `GET /me/driver-application`, `PUT /me/driver-application/consent` |
| `{admin}` | `POST /admin/invites`, `GET /admin/members` |
| ANY (any of the four roles) | `GET /hazards`, `GET /hazards/fire`, `GET /zones`, `WS /live` (the WebSocket authenticates in its handler, not by header) |
| OPS (`operator`, `admin`) | `GET /households`, `POST /households`, `GET /drivers/applications`, `GET /drivers/applications/count`, `POST /drivers/applications/{app_id}/approve`, `POST /drivers/applications/{app_id}/reject`, `GET /ops/control`, `POST /ops/control`, `GET /calls`, `GET /calls/{call_id}`, `POST /calls/dial`, `POST /plans/solve`, `GET /plans/latest`, `GET /requests/open`, `POST /requests/{request_id}/escalate`, `POST /requests/{request_id}/close`, `POST /roads/closures`, `GET /vehicles`, `POST /assignments/{assignment_id}/approve`, every `/sim/*` (not in prod) |
| `{driver}` + OPS (owner check) | `GET /vehicles/{vehicle_id}/run`, `POST /assignments/{assignment_id}/accept`, `POST /assignments/{assignment_id}/decline`, `POST /assignments/{assignment_id}/progress`, `POST /assignments/{assignment_id}/cancel` |
| `{driver}` (owner check; ops only on simulated vehicles, not in prod) | `POST /vehicles/{vehicle_id}/presence`, `POST /vehicles/{vehicle_id}/position`, `POST /vehicles/{vehicle_id}/safety` |
| `{driver}` + OPS | `POST /hazards/photo` |
| internal | `/agent/*`, `/persona/*`, `PATCH /households/{household_id}/record` |
| internal_or_ops | `POST /zones/{zone_id}/status` |

- **HEAD** is checked with the GET row for the same path (no route answers HEAD today: `405`).
- **Tokens:** 30 s of clock skew is allowed on `exp`/`iat`. A token whose key ID isn't in the cached WorkOS JWKS fetches the set again at most once a minute per process; otherwise it is `401` at once.
- **Owner check:** a driver may act only on the vehicle whose `ownerUserId` is their user ID (an offer counts as its vehicle's). Anything else is `403`, written to `audit` as `kind: "denied"`.
- **Audited views:** `GET /households`, `GET /calls`, `GET /calls/{call_id}`, `GET /requests/open` and `GET /drivers/applications` (kind `driverApplications`, application IDs) write one `audit` doc per call, `{userId, role, kind, ids, at}`, with `count` and the first 100 household IDs shown (`truncated: true` when cut; never the data). A view that showed nobody (no IDs) writes nothing. `audit` docs expire after 90 days. For ops only, `GET /vehicles/{vehicle_id}/run` (kind `run`, polled by Fleet) is coalesced: one doc per operator, vehicle and fixed 10-minute window (`_id` keyed by the window, upserted), with `vehicleId`, every household shown in that window in `ids`, `count`, `at` (first view) and `lastAt`. `GET /vehicles` (cars and positions, no resident data) is not audited. *Changed (code review).*
- **Rate limits** (per user, in memory; `429` with `Retry-After`): `POST /me/join` 10/min, `PUT /me/household` 20/h, `POST /me/driver-application` 5/h.

### Endpoints

The simulator (`/sim/*`) is served only when `ENV` is not `prod`; in prod every `/sim` path is a 404. The web app reads `env` from `/health` and hides the sim controls in prod. In prod the API also ignores stored `standIns.voice`, `drivers` and `approval`. Stored `realCalls` and `fireZones` still apply (default on); operators change them with `/ops/control`.

Phone numbers are private: no response or `/live` event includes `phone`, `standInPhone` or `phoneKey` (`PRIVATE_FIELDS`, dropped by `out()` in `api/core/util.py`, which every route uses). Only the token-gated `/persona` views return them.

| Method | Path | Body → Response |
|---|---|---|
| POST | `/agent/start` | `{cartesiaCallId?, callerPhone?, callType, householdId?, callId?}` → `{say: [str], stage, callId, householdId, callType}`. The server picks the household: the call we dialed (matched by `cartesiaCallId`), else the real household with `callerPhone` (inbound), only when exactly one real household holds that number (numbers aren't verified yet: a shared number is an unknown caller, `404`, logged with a count only). `householdId`/`callId` in the body are honored only when `ENV` is `dev` or `test`; otherwise no match is `404`. |
| POST | `/agent/turn` | `{callId, householdId, text, language}` → `{say: [str], stage, done, record, requestStatus}`. `409` unless `/agent/start` recorded a call with this `callId` for this `householdId`. |
| POST | `/calls/dial` | `{householdId}` → `{callId}` (real call via Cartesia, or stand-in). A real household without `consent.calls: true` → `409 "no consent to automated calls"` |
| GET | `/calls?limit=` | → `[call summary + household]`, most recently active first |
| GET | `/calls/{id}` | → call summary + `turns` + open `request` |
| PATCH | `/households/{id}/record` | partial record → household |
| GET | `/households?zoneId=` | → `[household]` |
| GET | `/requests/open` | → `[request + household]` sorted by deadline |
| POST | `/requests/{id}/escalate` | `{reason}` |
| POST | `/requests/{id}/close` | `{reason: resident_left\|duplicate\|dispatcher}` → request (closed). No callback |
| POST | `/plans/solve` | `{solver: batched\|greedy\|ortools}` → plan (default batched; ortools runs batched) |
| GET | `/plans/latest` | → newest plan + every live `proposed`/`offered` assignment (any version), by ETA |
| POST | `/assignments/{id}/approve` | → assignment |
| POST | `/assignments/{id}/accept` | → `{result: accepted\|changed}` |
| POST | `/assignments/{id}/decline` | → assignment |
| POST | `/assignments/{id}/cancel` | driver can't make it (their own pickup), or ops withdraw it → revoke. The request move and `assignment_revoked` are logged with reason `driver cancelled`, or `withdrawn by an operator` and `by: <user id>` |
| POST | `/assignments/{id}/progress` | `{status: en_route\|arrived\|completed, etaMinutes?}` → assignment. Driver app + stand-in drivers |
| POST | `/vehicles/{id}/position` | `{lon, lat, heading, speedMps}` |
| POST | `/vehicles/{id}/safety` | `{state, lon, lat}` |
| GET | `/vehicles` | → `[vehicle]` |
| GET | `/vehicles/{id}/run` | → `{vehicle, offers[], run[], shelters[], seats, now}`; `seats` = `{capacity, wheelchair, used, usedWheelchair, offered, offeredWheelchair, left, leftWheelchair, leftIfAllAccepted, onBoard, laterTrips}` for **this trip** (on board + pickups before the next shelter drop-off; `laterTrips` = accepted riders after it); each offer/stop = assignment + `request {id,status,need,deadlineAt,escalation}` + `household {id,address,location,language}` |
| POST | `/vehicles/{id}/presence` | driver app open (every ~20 s) → `{ok}`; stand-in drivers leave the vehicle alone for 2 min |
| POST | `/roads/closures` | `{geometry, source}` → triggers re-plan |
| GET | `/hazards` | → `{hazards, closures, shelters, zones}`: fire front, detections, road closures, shelters, zone outlines (what the console map draws) |
| GET | `/hazards/fire` | `?at=ISO` (default now) → `{fire: {runId, label, simulated, source: model, ignition, ignitedAt, endsAt, at, elapsedMin, windFromDeg, burned: ring, acres, active: [{lon, lat, frp, ageMin}], hotspots, activity: [{at, hotspots, frp}], homesReached, homesTotal, zones: [{zoneId, level, touchAt, goAt, setInMin, goInMin}]}}` (`zones` = what the fire alone says each zone should be at `at`; read-only), or `{fire: null, reason}` before any seed. Scenario input, not a forecast. *Added with the fire map.* |
| POST | `/hazards/photo` | multipart image + lon/lat → hazard (not built: 501) |
| GET | `/zones` | → `[zone]` |
| POST | `/zones/{id}/status` | **Internal token or an operator.** `{status, sourceUrl}` → the zone (`source: webhook` for the internal token, `source: operator` + `updatedBy` for an operator); `set`/`go` starts dialing. The hook for a county alert feed |
| POST | `/sim/seed` | `?scenario=pocket-fire\|scottsdale-fire&homes=&seed=42&census=none\|instant&firstArrivalMin=90` → replaces the simulated world. `pocket-fire` (Oak Creek Canyon, default): 200 homes, 8 vehicles, 2 shelters, 2 zones. `scottsdale-fire` (North Scottsdale): ~6,000 homes, 132 vehicles (20 ambulances, 90 neighbors), 5 shelters, 9 zones. Real households stay |
| POST | `/sim/drive-test` | `?speedup=10&homes=200` → fresh world (instant census), auto-approve + stand-in drivers on, one solve. Vans then move once a second along the scenario's roads (SR 89A or the Phoenix grid) at 35 km/h × speedup. → `{world, plan, speedup, kmhOnScreen, metersPerSecond}` |
| POST | `/sim/drive-test/stop` | → stand-in drivers + auto-approve off, speed 1×, `realCalls` stays off, queued callbacks to real phones dropped. → control view + `callbacksDropped` |
| GET | `/persona` | **Internal token.** `?address=&phone=&includeSimulated=` → `{people: [{householdId, address, phone, simulated, zoneId, role, reach, language, claimedAt, location}], volunteers: [{vehicleId, driverName, phone, homeId, location}]}`. Not shown in the web app |
| GET | `/persona/{householdId}` | **Internal token.** → the person and phone on that address |
| PATCH | `/persona/{householdId}` | **Internal token.** `{address?, phone?}` (US E.164). A number moved here is released from its other houses |
| DELETE | `/persona/{householdId}` | **Internal token.** Take the person off the house: back to a simulated stand-in, open request closed, offers withdrawn, queued callbacks dropped |
| DELETE | `/persona/volunteers/{vehicleId}` | **Internal token.** Remove a volunteer car (accepted pickups are revoked and re-planned) |
| POST | `/sim/census` | `?perSecond=0&zones=a,b` answer unreached simulated homes from their personas (no calls) → `{requests}`. `perSecond > 0`: background waves, fire-first → `{started: true}` |
| GET | `/sim/scenario` | → `{name, title, bounds: [[w,s],[e,n]]}` the loaded world and the box the console frames *(added: North Scottsdale)* |
| GET | `/sim/evacuation` | → the whole night as timelines (minutes from the warning): `{t0, callMin, endMin, fire[{t, ring}], vehicles[{id, name, kind, seats, path[[lon,lat,min]], loads[[min,seats]], riders}], riders[[lon,lat,pickup,drop,vehicle,fire]], selfEvac[[lon,lat,leave,[lon,lat,min…],fire]], stayed[], unreached[], summary}`. Planned with the live planner; writes nothing; simulated *(added: Play evacuation)* |
| POST / GET | `/sim/control` | `{standIns?: {voice, drivers, approval, fireZones, realCalls}: bool, speedup?: 1–600}` (partial updates) → `{standIns, speedup}`. `drivers`: simulated vehicles accept after 6 s and drive their runs; `speedup`: they drive and board N× faster |
| GET | `/me` | → `{userId, email, role, household: bool, driverApplication: pending\|approved\|rejected\|null, vehicleIds: string[]}`. `role` is the token's (null before joining); `email` is null if WorkOS can't be reached; `vehicleIds` is a driver's own real vehicles (`ownerUserId`), `[]` for every other role |
| POST | `/me/join` | → `{role, organizationId}`. Idempotent: makes the caller a member of the Way Out organization (`resident`), promotes a **verified** email in `ADMIN_EMAILS` (case-insensitive) to `admin`, never demotes. The new role is in the token after the next session refresh |
| GET / PUT | `/me/household` | `{address, lon, lat, people: 1–30, mobility: [record.mobility values], phone: +1 and 10 digits, consent: {calls, texts}, language?: en\|es}` (`language` left out: a new household starts `en`, an existing one keeps its language) → the caller's household (GET: or `null`), with `request: {id, status, updatedAt} | null`: the household's latest open ride request (status not `closed`, not a duplicate), so a reload shows where the ride stands. `phone` may be left out once the household exists (the stored number is kept); the first save without it is `422` on `phone`. The server stamps `consent.at`, `consent.textVersion`, `consent.source: self`, `simulated: false`, `ownerUserId` and `zoneId` (the **non-simulated** zone outline holding the point, else null: a simulated fire never moves a real home's zone) |
| POST | `/households` | **Ops.** Same body plus `name`; `consent.calls` must be true (verbal consent, `consent.source: operator`, `recordedBy`) → household |
| POST / GET | `/me/driver-application` | `{name, phone, seats: 1–8, wheelchair: bool, address, lon, lat, consent: {calls, texts}}` → application (`pending`); `409` while one is pending or approved. GET → the latest, or `null` |
| PUT | `/me/driver-application/consent` | `{calls, texts}` → the caller's open (pending or approved) application with its consent changed and stamped (`at`, `textVersion`, `source: self`); also written to the car an approval gave them. `404` without an open application *(added)* |
| GET | `/drivers/applications/count` | → `{pending: n}`. A count only: not audited *(added)* |
| GET | `/drivers/applications` | `?status=pending\|approved\|rejected\|all` (default pending) → `{applications: [application], truncated}`: oldest first, except `all`, newest first. At most 500; `truncated: true` when there were more. Audited. *Changed: was a bare list* |
| POST | `/drivers/applications/{id}/approve` | → `{application, vehicleId}`: WorkOS role `driver` (never demotes ops), their own real vehicle (`ownerUserId`, with the application's `consent`). Approving again after a failure part-way (approved, no `vehicleId`) finishes it; `409` once it has its car, or if it was rejected; `409` "Operators and admins can't be drivers" when the applicant's role is now `operator` or `admin` (the application stays pending; reject it). One approval at a time: it holds a lease (`approving`, `approvingAt` on the application, cleared when done or when it fails); a second approve meanwhile is `409` "Someone else is approving this application", and only the lease holder sends the application back to pending on a WorkOS failure. A lease older than 2 minutes (a crashed approval) is taken over |
| POST | `/drivers/applications/{id}/reject` | → application (`rejected`). Role unchanged; they may apply again |
| POST | `/admin/invites` | `{email, role: operator\|admin}` → `{id, email, role, state, expiresAt}`. WorkOS emails the invitation |
| GET | `/admin/members` | → `[{userId, email, firstName, lastName, role, status}]` |
| GET / POST | `/ops/control` | `{realCalls?, fireZones?}: bool` (partial) → `{realCalls, fireZones}`. Same `simControl.standIns` keys as `/sim/control`; served in prod |
| GET | `/health` | → `{ok, env, version, gitSha}`. `gitSha` = `GIT_SHA`, else Render's `RENDER_GIT_COMMIT`, else `local` |

### Phone agent (`/voice/<VOICE_KEY>`, only when `VOICE_MOUNT=true`)

The Cartesia Line SDK app from `voice/main.py`, mounted by `api/voice_mount.py`. Its shapes belong to the SDK (cartesia-line), not to us. The SDK's routes have no auth, so the secret `VOICE_KEY` path segment is the lock: any other path is a 404. Cartesia connects with `cartesia connect --url <api-url>/voice/<VOICE_KEY>`.

| Method | Path | Body → Response |
|---|---|---|
| GET | `/voice/<VOICE_KEY>/status` | → `{status: "ok", timestamp, service}` |
| POST | `/voice/<VOICE_KEY>/chats` | Cartesia call request → `{websocket_url: "/voice/<VOICE_KEY>/ws", cartesia_version, metadata}` |
| WS | `/voice/<VOICE_KEY>/ws` | Cartesia harness protocol: a `start` message, then caller events in, `message` / `end_call` out |


## 3. Live events (WebSocket `/live`)

Server pushes `{type, data, at}`. Source: MongoDB change streams. Documents are sent without `phone`, `standInPhone` and `phoneKey`.

**Signing in** (browsers can't send headers on a WebSocket, so the token goes in a frame):
- The client's first frame, within 5 s of connecting, is `{"type":"auth","token":"<WorkOS access token>"}`. The server replies `{"type":"ready","role":"admin|operator|driver|resident"}` and only then starts sending events.
- Close **4401**: no auth frame in time, a first frame that isn't one, or a missing, invalid or expired token. The server also closes 4401 when the token expires mid-stream (at its `exp`).
- Close **4403**: a valid token with no role.
- **Refresh without reconnecting:** before `exp`, the client may send another `{"type":"auth","token":...}` frame. If the new token is valid and has the same user (`sub`), the session runs until the new `exp`, the role and owned set are reloaded, and the server replies `ready` again. A bad token closes 4401, a different user closes 4401, a token without a role closes 4403. Any other client frame (pings) is ignored.

**Who sees which event** (anything not listed is ops-only, including new event types until this table says otherwise):

| role | sees |
|---|---|
| `admin`, `operator` | everything |
| everyone signed in with a role | `zone.updated`, `hazard.updated` |
| `driver` | `vehicle.moved`, `vehicle.updated`, `vehicle.safety` for vehicles whose `ownerUserId` is theirs; `assignment.updated` for assignments on those vehicles; `request.updated` for requests with an `offered`, `accepted` or `completed` assignment on those vehicles (dropped again when it is `declined`, `expired`, `replaced` or `revoked`); and, like a resident, `household.updated` for their own households (`ownerUserId`) and `request.updated` whose `householdId` is one of them. *Changed: drivers' own households added (/me).* |
| `resident` | `household.updated` for households whose `ownerUserId` is theirs; `request.updated` whose `householdId` is one of them |
| nobody but ops | `call.turn`, `plan.updated` |

The owned set is loaded at sign-in and kept current from the stream: a `vehicle.updated`/`household.updated` naming the user as `ownerUserId` adds that ID (and one naming someone else removes it), and an `assignment.updated` on their vehicle adds or drops its `requestId`.

| type | data |
|---|---|
| `household.updated` | household |
| `request.updated` | request |
| `assignment.updated` | assignment |
| `vehicle.moved` | `{id, lon, lat, heading}` (throttle to ≤ 2/s per vehicle) |
| `vehicle.updated` | vehicle (status, capacity, driver; anything except position/safety). *Added in v0.0 so the fleet list stays live.* |
| `vehicle.safety` | `{id, state, lon, lat}` |
| `call.turn` | `{callId, householdId, speaker, text, latencyMs, requestStatus, guardBlocked, stage, at}` |
| `hazard.updated` | hazard |
| `plan.updated` | plan summary |
| `zone.updated` | zone |

## 4. What the agent may say, by request status (code enforces this)

| Status | Agent says (template) | Never |
|---|---|---|
| none / `received` / `approved` | "You're on the rescue list as high priority. No driver has accepted yet. I'll call you back the moment one does. If you can leave safely, leave now. If fire reaches your home, call 911." | Any promise, ETA, "don't worry" |
| none, *before we know they need a ride* | "No driver is assigned to you. I need a few answers first to put you on the rescue list." (If they said they can leave: "You told me you can leave on your own, so no driver is assigned to you.") | Saying they're on the list when no request exists |
| `driver_accepted` | "A {vehicle} with {crew} is {eta} minutes away. The driver's name is {name}. I'll call again if anything changes." | An ETA the AI made up |
| `en_route` | "{name} is about {eta} minutes away." | "Stay put no matter what" |
| `reassigning` | "Your driver can no longer reach you. You're still at the top of the list. I'll call the moment a new driver accepts. If you can leave safely, leave now." | The old ETA. Silence |
| `arrived`/`closed` | "Your driver has arrived." / shelter name | Anything about other residents |

The AI writes only a short acknowledgment (≤ 6 words). `api/agent/honesty.py` drops it if it sounds like a promise while no driver has accepted, or if it contains any digits. It also always drops timing words ("soon", "minutes"), comfort ("you're safe") and advice ("stay put"), since those belong to templates.

## 5. Interpreter output (Claude JSON)

```jsonc
{
  "set": ["peopleCount=2", "mobility=power_wheelchair"],   // field=value changes from THIS utterance
  "guessed": ["mobility"],
  "answer": "yes|no|unclear",
  "emergency": "medical|flames",
  "flags": ["asks_ride","goodbye","asks_repeat","wants_time","not_to_agent","asks_what_to_do","asks_why"],
  "neighbors": ["the house across the street, she uses a walker"],
  "language": "es",
  "ack": "Thanks, a power chair."
}
```
- `mobility=wheelchair` is allowed in interpreter output when the kind of chair isn't said yet. It is never stored: the agent asks "manual or power?" and writes `manual_wheelchair` / `power_wheelchair`.
- `medical=none` means "no medical needs" and is stored as `medical: []`.
