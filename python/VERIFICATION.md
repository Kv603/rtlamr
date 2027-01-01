# Verification record

Run from `rtlamr/python`. Keep production data, USB and accounts separate. Use a test meter, an isolated channel or feed and disposable credentials. Do not paste credentials, full meter IDs or raw service responses into test logs.

## Offline cases

The Windows run with Python 3.14 passed all 48 tests, with no skips. This includes two checks of discovery mode, one using the compiled reader with synthetic samples. The browser check also covered a 390 × 844 display and a custom 47-minute overlay bookmark.

```sh
python3 -m unittest discover -s tests -v
```

On Windows use `py -3 -m unittest discover -s tests -v`. The tests use temporary SQLite files, controlled timestamps and loopback receivers. The two HTTPS tests require OpenSSL for a disposable certificate. The two binary integration tests require `rtlamr` on PATH, `bin/rtlamr.exe` on Windows or an absolute path in `TEST_RTLAMR`. Check the skipped count. Test names 01–31 follow the supplied acceptance checklist. Additional cases cover configuration errors, restart boundaries, clock alignment, outage flags, binary output and fallback behavior.

| Cases | Input and expected result | Observed on this Windows host |
| --- | --- | --- |
| 01–06 | Baseline, 10 × 10 Wh at 30 s, unchanged counts, 1 Wh, resets, split boundaries | Passed. 1.20 kW, 0.100 kWh, measured zero and 0.001 kWh retained. The 75 s gap split into 30 and 45 s. |
| 07–12 | 95 Wh correction, overlap at offset 37 s with 255→0 wrap, one full IDM, three missing windows, confirmed zero and retention | Passed. One result at 1.14 kW, 47 intervals on cold start, no gap total added, exact cutoff retained. |
| 13–17 | Local web server, duration and view fallback, live, recovered, missing and low values, blocked diagnostics and failure data | Passed. Both restricted routes returned 403 and the graph remained available. Browser inspection confirmed URL changes, zero baseline, dashed recovery, shaded missing time and local refresh. |
| 18–22 | Fresh pairs, duplicates, outage, IDM-only recovery and child exits | Passed. Timeout changed from 240 to 90 s. Silent periods reached 1, 2, 3 at 90, 180, 270 s. The simulated child stopped cleanly. |
| 23–27 | Disabled and slow destinations, steady power, original end time, live gap and offline gap | Passed. Local MQTT captured numeric topics and the tagged nanosecond point. Local HTTPS captured the four metrics and fields. Unknown reception details stayed absent. |
| 28–31 | Confirmation and delayed correction, 300/600/900 s retries, batch and replacement policy | Passed. Late unsent correction won, attempts survived reopening SQLite, timestamps were unique and chronological, only opted-in InfluxDB got a replacement. |
| Additional | Missing sections or credentials, invalid spacing, disabled targets, replay, early IDM, restart, identity guard, outage flags and latest-only uploads | Passed. Incomplete targets were skipped, unaffected targets remained usable and diagnostics contained no supplied secrets. |
| Compiled reader | Synthetic Manchester I/Q for two IDs, SCM+ and IDM, plus a separate silent stream | Passed. The local Windows Go binary filtered the other meter, emitted both real JSON formats, restored 47 windows and restarted on silence. No RF was transmitted. |

Retain the verbose test output with the revision and date when repeating this suite. An earlier test queued five minutes before polling a live topic, which correctly discarded stale values. Case 24 now polls on arrival as the live worker does.

## TED Pro graph and meter messages

The updated Windows run passed 79 Python tests and 35 JavaScript tests with no skips. Run `python3 -m unittest discover -s tests` and `node --test tests/*.test.mjs` from `python`. The TED cases cover independent readings and histories, a zero reading, window clipping, missed polls, expiry, restart and retention.

Headless Edge used synthetic readings from a loopback monitor with in-memory storage and publishing disabled.

| Check | Observed |
| --- | --- |
| Inspect a 30-minute graph and switch views | Live detail drew red SCM+ and blue TED Pro steps. The tooltip showed both values. Overlay added a teal average. The five-minute average view omitted TED. |
| Compare current power above all three graphs | TED Pro stayed blue and SCM+ stayed red, matching their lines. Both showed independent ages. A zero stayed visible, a held estimate was labeled, and a stale source cleared its own value. Disabling TED restored the single SCM+ reading. |
| Inspect recent IDM and SCM+ messages at widths from 320 to 1280 pixels | All soft wraps followed commas. Selecting a full message preserved the original text. Both samples fit without horizontal scrolling. HTML-like text stayed literal. |

## Emporia Vue

On Windows, `python3 -m unittest discover -s tests` and `node --test tests/*.test.mjs` passed all 88 Python and 37 JavaScript tests. The Emporia tests use simulated PyEmVue clients and temporary SQLite databases. They cover account and device selection, incomplete readings, authentication and request failures, recovery, stale data, source priority, MQTT expiry, retention and isolation from radio energy calculations.

Separately, PyEmVue 0.19.3 parsed simulated V1 device and usage responses. A top-level monitor with a child panel returned a single Mains value of 0.04 kWh for 00:00–00:01 UTC. The monitor reported 2.4 kW. No live account or cloud login was used.

Headless Edge showed purple Emporia, blue TED Pro and red SCM+ readings with matching lines, keys and a shared tooltip. The layout fit widths from 320 to 1920 pixels. The average view kept the readouts and omitted the live lines. Disabling TED selected Emporia on the wall display. With neither optional source, only SCM+ remained.

For a live installation, compare the same completed minute in the Emporia app and the dashboard. Check the minute end and poll status in diagnostics. Confirm that a failed poll leaves the timestamp intact, expiry removes the live reading, and the next valid minute restores it.

## Wall display

Run `node --test tests/wall.test.mjs` from `python` for the chart calculations. All eight tests passed using Node 24. The monitor itself needs no Node installation.

The following checks used headless Chromium-based Edge on Windows, the six-hour synthetic replay and simulated browser responses. Replay used a loopback server and in-memory storage with publishing off.

| Check | Observed |
| --- | --- |
| Open `/?display=wall` and resize | The summary, plot and legend fit at 1280 × 720, 1920 × 1080 and 1024 × 550. No scrolling or clipping. |
| Select Full Screen from a 47-minute average view | Escape left the wall layout in place. Dashboard restored the exact URL and range. Back, forward and reload preserved the expected views. |
| Compare zero, recovery and outage | A measured zero reached the baseline. Only the average continued through recovery. Both curves broke for an outage. |
| Simulate stale data and a failed refresh | Current power cleared. Historical figures remained visible and the next successful poll restored the current value. |
| Simulate 72 hours of data | The 500 kW test peak survived smoothing and the full coverage notes stayed hidden. |

Physical Raspberry Pi verification remains pending. Load the direct URL in the existing Chromium kiosk, then reload it. Check the first display, automatic refresh, readability at viewing distance and absence of scrollbars with the kiosk's actual resolution and zoom.

## Printed City

Run `python3 -m unittest discover -s tests` and `node --test tests/city.test.mjs tests/wall.test.mjs` from `python`. The city tests cover meter boundaries, overlapping readings, gaps, recovered values, replayed responses, clock advancement, the five-hour energy total and all 24 launch hours.

Desktop checks used Chromium-based Edge on Windows, an in-memory Python replay on loopback with publishing disabled, and timed synthetic graph responses.

| Check | Observed |
| --- | --- |
| Load `/?display=city` at 1920 × 1080 and 1280 × 720 | The view filled the window without scrollbars. The printer layer updated about 30 times per second in a short 1080p desktop sample. |
| Open from a 47-minute overlay | The city requested a 65-minute overlay to cover the last 12 completed intervals and current print. Dashboard and Back restored the original range. Re-entry left one refresh loop. Denied full screen kept the city usable. |
| Start just before the hour and advance a simulated browser clock | Five hours at 1.2 kW showed 6.0 kWh. The five-second requests skipped the total. At the hour, a partial 12.456 kWh showed 12.5 kWh. A failed hourly request retried on reconnect. Zero showed 0.0 kWh and missing data showed a dash. |
| Inspect sunlit and moonlit scenes with Emporia selected | Three overlapping ridges with rounded summits framed the city in both palettes. The Emporia power label and five-hour total stayed clear of the ridge line at 960 × 540. |
| Vary the local launch hour | The day and night choices changed at 06:00 and 18:00. A 17:59 launch kept its sun through an outage past 18:00. Reloading selected the moon. |
| Supply zero, a gap and a late average | The zero platform and missing barrier were distinct. A recovered 4.8 kW average replaced the barrier with a striped tower without a peak. |
| Repeat a report, lower power, then simulate stale data | The repeated response left energy unchanged. After three minutes at 7.2 kW and another minute at 3 kW the print rose from 0.360 to 0.410 kWh. Stale data cleared power and stopped the nozzle. |
| Disconnect for 15 minutes with a 243-second meter offset | Exactly three new barriers appeared. Reconnection restored the hour, including the 5.52 kW average and 7.2 kW peak for a 0.460 kWh print. |

The landmark tests use controlled random choices to check all three positions, the first six distinct designs, and both choices from the two least recently used. They follow 24 prints into history and check that zero readings, gaps, and late corrections leave existing designs in place.

In headless Chromium on Windows, synthetic day and night readings at 1280 × 720 and 1920 × 1080 produced the same skyline after a repeated poll and a resize back to the original dimensions. A flag tower went from the active print to a gap and returned as a striped flag tower. All six designs fit the existing lot and matched the generic tower’s height at six sizes from 2 to 278 logical pixels.

Physical Raspberry Pi 4 verification remains pending. At the kiosk's normal 1920 × 1080 zoom and viewing distance, check label contrast, CPU use and the 30 fps target through a five-minute rollover and a reconnect.

## Marble Machine

Run `python3 -m unittest discover -s tests` and `node --test tests/marbles.test.mjs tests/city.test.mjs tests/wall.test.mjs` from `python`. The motion tests cover drop timing, scale thresholds, changes during a fall, stops, long pauses, pin contacts and slot clearance.

Desktop checks used headless Edge on Windows with a loopback Python monitor, an in-memory database, synthetic SCM+ pairs and publishing disabled. Controlled responses supplied the scale and failure cases.

| Check | Observed |
| --- | --- |
| Open `/?display=marbles` at 1920 × 1080 and 1280 × 720 | The machine fit without scrolling. At 7.2 kW the hub showed 7.2 and the scale showed 1 Wh per drop at two drops per second. |
| Start from a 47-minute overlay and return | The machine requested a one-minute average query for its latest reading. Dashboard and Back restored the overlay. Repeated entry left a single refresh loop. Keyboard access, idle controls and the fallback when full screen was denied worked. |
| Vary demand from 17 to 19, back to 17 and then 14.4 kW | New drops used 1, 2, 2 and 1 Wh respectively. A jump to 500 kW selected 50 Wh. |
| Supply a baseline, a stale reading with retained kW, a failed refresh and a measured zero | Missing power displayed a dash. The wheel parked while the last marbles fell. The board then stayed still. Reconnection with the same reading resumed motion and zero displayed 0.0 kW. |
| Sustain 18 kW at 1080p | The desktop browser drew about 30 frames per second over ten seconds at five drops per second. Drawing stopped on exit. |
| Advance three seconds at 2.5 kW | The 16-tooth gear turned one eighth of a revolution counterclockwise. The 8-tooth gear turned one quarter clockwise. |
| Resize the board from 960 × 540 to 1440 × 810 | Five pins were silver and stayed in the same positions. The motion tests checked the extra rebound, unchanged landing points and clearance at five drops per second. |

Physical Raspberry Pi 4 performance remains unverified. Check sustained maximum flow at the kiosk's usual zoom, text contrast at viewing distance and recovery after a connection interruption.

## Compose and platform checks

```sh
python3 tests/compose_check.py --config-only
python3 tests/compose_check.py
sh tests/platforms.sh
```

The first command only needs the Compose CLI. Set `COMPOSE_BIN` to use a standalone CLI. The second needs Linux Docker Engine, uses an isolated project and temporary directory, builds both images and uses a neutral I/Q simulator in place of the device. The final script needs Buildx with suitable native builders or emulation. It builds and loads each image locally and checks its architecture and binaries. Record native and emulated results separately.

| # | Check | Result here |
| --- | --- | --- |
| 1 | Resolve Compose, build images, verify Python, SQLite, assets, reader and radio | Configuration passed with Compose v5.8.1. Engine builds pending. |
| 2 | Delay simulated radio and check both pages and retry count | Engine test pending. Windows child and web tests passed. |
| 3 | Restart simulated radio and verify a fresh reader connects | Engine test pending. |
| 4 | Terminate only the child and verify restart with pages available | Engine test pending. Native child test passed. |
| 5 | Seed two confirmed windows, one sent, one pending. Recreate and compare the last attempt | Engine test pending. SQLite reopen tests passed. |
| 6 | Use custom data path, address and port. Run with database on read-only mount | Configuration passed. Read-only container check pending. |
| 7 | Check the web mapping and that only radio gets a single device | Configuration passed. Actual container and device inspection pending. |
| 8 | Build and run linux/amd64, linux/arm64 and linux/arm/v7 | Cross-compiled Go reader for all three using Go 1.26.12. Verified ELF machine IDs 62, 183 and 40. No image execution or emulation here. |
| 9 | Disable local profile, disconnect and restore simulated external radio | Remote configuration resolved to monitor alone. Runtime pending. |
| 10 | Switch local to remote with the same data path | Engine test pending. Verify USB release on actual host. |

Docker Engine and WSL were unavailable during these checks. In a subsequent native Windows test, WinUSB recognized an RTL-SDR Blog V4 with an R828D tuner. The local reader connected after a startup retry. Both web pages responded with HTTP 200, all four publishers were disabled and there were no send attempts. A separate unfiltered hardware scan decoded SCM+ and IDM messages. The local meter identity and unit calibration still require confirmation.

## Installation and cutover

1. Stop the old reader first. Start a single radio with the intended device selected. On each x86-64 and ARM host inspect `docker compose ps` and the devices in `docker inspect` for each container. Confirm the monitor has no USB access, only the web endpoint is published and valid messages return after restarting the radio. Repeat in remote mode without starting a local radio. Arrange any remote disconnect with its operator.
2. With no simultaneous monitor, capture the installed reader output for the selected meter. Example for a native radio, replacing the sample ID. Keep the capture private.

   ```sh
   rtlamr -server=127.0.0.1:1234 -msgtype=scm+,idm -filterid=12345678 -format=json -duration=20m > capture.jsonl
   ```

   Expect timezone-aware `Time`, `Type` and `Message`. Check SCM+ `EndpointID` and `Consumption`, IDM `ERTSerialNumber`, `ConsumptionIntervalCount`, `TransmitTimeOffset` and the 47 differentials. Wait longer if needed. A meter that transmits only SCM+ cannot supply IDM recovery.
3. Compare several IDM end times calculated as `Time - TransmitTimeOffset / 16 seconds` with the configured phase. Use seconds modulo 300 for `interval_offset`. Check repeated values, not one delayed packet. The diagnostics page reports the last rejected phase. Compare cumulative count changes against the physical display over a known period. Sum overlapping IDM changes in the same windows and compare with live estimates. Set both scales independently. Use a fresh data path when changing scales or phase. Verify zero and a known load before enabling any publishing.
4. Test each destination in isolation. Check the numeric MQTT values, original nanosecond timestamps through the actual subscriber, multiline handling and same-time replacement before enabling either Influx option. Check a historical JSON batch and, if wanted, multiple CSV timestamps on the installed IoTPlotter feed. Check the four ThingSpeak fields, original UTC times and uniqueness on a fresh test channel. Compare recovered rows with SQLite including absent gap or raw count.
5. Record the exact UTC transition time, site configuration, expected and observed measurements, and any redacted mismatch. Confirm the new chart and subscribers use kW for power and kWh for interval energy. Live scale, interval phase, receiver, remote bridge and production API checks are outstanding. Follow the rollback instructions in [README.md](README.md) if necessary.
