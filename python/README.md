# Makerspace power monitor

Run commands from `rtlamr/python`. The service needs Python 3.11+ with SQLite 3.31+. Only the optional [Emporia Vue integration](#optional-emporia-vue) needs an additional Python package. A live installation needs the Go reader from this checkout and one `rtl_tcp` server. No publisher is required.

## Try it without a radio

```sh
python3 monitor.py --replay examples/sample.jsonl
```

On Windows use `py -3` in place of `python3`. Open the [power graph](http://127.0.0.1:8080/) and [reader diagnostics](http://127.0.0.1:8080/stats.html). The short fixture has 11 reports, 10 pairs at 1.20 kW and one interval at 0.100 kWh. For six hours with held power, a confirmed zero, a recovered gap and an unresolved gap, run the following in a POSIX shell.

```sh
python3 examples/demo.py > /tmp/amr-demo.jsonl
python3 monitor.py --replay /tmp/amr-demo.jsonl
```

PowerShell equivalent

```powershell
py -3 examples\demo.py | Set-Content -Encoding ascii "$env:TEMP\amr-demo.jsonl"
py -3 monitor.py --replay "$env:TEMP\amr-demo.jsonl"
```

Replay loads newline-delimited reader output into memory, disables publishing and never starts a reader. The clock advances from the last timestamp, so the last reading will become stale. Use the matching meter ID and scale for your own captures.

## Watch meter IDs for two minutes

With `rtl_tcp` running and available, run `python3 watch_meters.py` or `py -3 watch_meters.py` on Windows. The script looks for `rtlamr` in `python/bin` and then on PATH. Use `--reader PATH` to select a different executable or `--server HOST:PORT` to change the default `127.0.0.1:1234`.

```sh
python3 watch_meters.py
python3 watch_meters.py -filterid=12345678,87654321 -msgtype=scm+,idm
python3 watch_meters.py -msgtype=scm --seconds 30
```

The default is `-msgtype=scm,scm+,idm` with no ID filter. You can repeat `-filterid` or supply a comma-separated list. Each reading prints its meter ID, message type and checksum status immediately. The ID comes from `ID` for SCM, `EndpointID` for SCM+ and `ERTSerialNumber` for IDM.

The bundled `rtlamr` drops frames that fail its integrity checks before emitting JSON. The watcher reports `checksum=valid` for the messages it receives from those parsers. It does not recalculate checksums. If another reader supplies a Boolean `ChecksumValid` on the record or inside `Message`, the watcher uses that result. Unrecognized types without a result show `checksum=unknown`.

After 120 seconds or Ctrl+C, the script prints a tab-separated summary, lowest total first. Ties sort by numeric ID. Each row starts with the total and meter ID, followed by counts in the selected message type order. Every printed reading counts, including repeats. Reader diagnostics go to standard error.

```text
87654321    SCM+    checksum=valid
12345678    SCM+    checksum=valid
12345678    IDM     checksum=valid

Count    Meter ID    SCM    SCM+    IDM
1        87654321    0      1       0
2        12345678    0      1       1
```

## Windows USB test

If the local ID is unknown, run `py -3 windows_test.py --discover 120` after the USB setup below. This replaces the meter filter with a two-minute scan for SCM+, IDM and legacy SCM. Omit the number for the same default or use a longer duration for sparse transmissions. No web server or publisher runs in this mode. The scanner writes only IDs, endpoint type codes, separate packet counts and the time between first and last detections to a timestamped CSV in `data/windows-test/`. Match the endpoint ID to your meter label. Reception counts alone cannot identify the nearest meter. Only SCM+ supports live detail here. IDM provides interval history and legacy SCM is discovery-only.

When discovery ends, use `py -3 windows_test.py --meter 12345678` with the matching ID. This overrides the old script for that run only.

If SCM+ is arriving but diagnostics show repeated misaligned IDM packets, check that **Last rejected IDM phase** stays consistent across several reports. Stop the test, then add `--interval-offset N` using the observed phase in seconds (0–299). This uses a separate test database named for the meter and offset. The original test history and site settings stay intact.

1. Connect the antenna and the RTL-SDR. Close SDR programs and stop any other reader using this device. Check that Windows has a compatible WinUSB driver for the receiver. Follow the [manufacturer's Windows guide](https://www.rtl-sdr.com/rtl-sdr-quick-start-guide/) for your model. If using Zadig, verify the exact dongle and interface 0 before changing a driver. Leave unrelated USB interfaces alone.
2. This workspace has a local x64 build in `bin/rtlamr.exe` and the radio utilities in `bin/rtl-sdr`. These are untracked machine-local files. On a clean checkout build with `go build -mod=vendor -o bin/rtlamr.exe ..` from this directory and extract the matching x64 `rtl_tcp.exe`, `rtlsdr.dll` and `rtl_test.exe` from the [RTL-SDR Blog Windows release](https://github.com/rtlsdrblog/rtl-sdr-blog/releases/tag/V1.4.1) into `bin/rtl-sdr`. Keep the DLL next to the programs.
3. Run the test from PowerShell. It reads only a literal numeric `$METER` assignment in `../../scripts/oldscript.pl`. Use `--meter 12345678` with your actual ID to override it. Options include `--device 0`, `--port 8080`, `--radio-port 1234` and `--config config/site.toml`.

```powershell
py -3 windows_test.py
```

The launcher binds the web and radio ports to loopback, starts its own radio and monitor, forces publishing off and keeps a separate database per meter under `data/windows-test/`. Press Ctrl+C to stop both. A running reader means the radio is connected. Look for increasing valid SCM+ and IDM counts on [diagnostics](http://127.0.0.1:8080/stats.html). Live power appears after the first counter increase or a confirmed zero. Check the phase and scale below before trusting the units. If the radio exits, read its console output, then test the device alone with `.\bin\rtl-sdr\rtl_test.exe -d 0`. Stop the device test before retrying.

To test publishers later, stop the launcher. Run `.\bin\rtl-sdr\rtl_tcp.exe -a 127.0.0.1 -p 1234 -d 0` in one terminal and the regular monitor in another. Set `reader = 'bin\rtlamr.exe'` in `config/site.toml` and set the actual meter ID there. Use `py -3 monitor.py --config config/site.toml`. Stop both terminals when finished.

## Regular installation

Copy `config/monitor.toml` to `config/site.toml`. Set the meter, reader path, radio server, scales, timing, retention, web access and any desired publishers. Paths are relative to the process working directory. Create the writable parent directory for the database. The monitor refuses to substitute temporary storage or reuse a database for another meter, scale or interval offset.

For Linux without Docker, put `rtlamr` on PATH or use an explicit path. A sample build and startup are below. Omit the radio command if using an existing server.

```sh
mkdir -p bin data
go build -mod=vendor -o bin/rtlamr ..
cp config/monitor.toml config/site.toml
# Edit config/site.toml and set reader = "./bin/rtlamr" and your meter ID.
rtl_tcp -a 127.0.0.1 -p 1234 -d 0
# In another terminal from rtlamr/python
python3 monitor.py --config config/site.toml
```

The actual child command is `rtlamr -msgtype=scm+,idm -filterid=METER -format=json -server=HOST:PORT`. The supervisor waits for the checked-in reader's `rtl_tcp GainCount` log marker or a line of output. It never takes a second radio connection. The default startup limit is 20 seconds. The first unexpected exit causes an immediate retry, then delays increase up to 60 seconds. Stop with Ctrl+C or SIGTERM.

### Docker Compose on Linux

Use Docker Engine with Compose v2 or later and BuildKit. The same project supports x86-64, ARM64 and ARMv7. Build from the whole checkout so the monitor build can use the vendored Go source. Per-Dockerfile ignore lists exclude data, settings and credentials.

1. Create `./data` on local writable storage. Set `MONITOR_UID` and `MONITOR_GID` to its owner's numeric IDs (`id -u` and `id -g`). Use the same identity for the configuration files. Missing host directories fail startup. Bind mounts place the database, WAL and shared-memory journal together under `/data` and mount `/config` read-only.
2. For **local USB** copy `.env.example` to `.env`. Find the receiver with `lsusb`. Bus 001 device 005 corresponds to `/dev/bus/usb/001/005`. Set `RTL_USB_DEVICE` to that exact node. Only `radio` receives it. Use device index 0 when only one dongle is visible. Check node permissions, host udev rules, competing DVB drivers and other applications if opening fails. After unplugging, rediscover the address, update `.env` and run `docker compose up -d --force-recreate radio`. The monitor reconnects to `radio:1234`.
3. For **remote radio** instead copy `.env.remote.example` to `.env` and set `RTL_TCP_SERVER` to the remote host and port. Leave `COMPOSE_PROFILES` empty and remove any exported local profile. Only `monitor` starts. No USB device or local radio is required. Keep the external radio on a trusted network. This service does not manage it.
4. Set `CONFIG_FILE=site.toml` if using your site copy. Set the actual meter, scale and offset in `.env` or leave those variables empty to use TOML. Compose overrides the internal address, port and database. `WEB_ADDRESS` and `WEB_PORT` select the host endpoint. The radio has no published port.
5. Validate and start. Check that the service list matches the selected mode.

```sh
mkdir -p data
docker compose config --services
docker compose up -d --build
docker compose ps
docker compose logs --tail=50 monitor
```

To switch modes, run `docker compose down` **before** changing the profile. Keep the same meter, scales, phase and data directory, then start with the new settings. Recreate just the monitor with `docker compose up -d --build --force-recreate monitor`. The graph and upload ledger survive replacement. An unreachable radio causes retries while both pages stay available.

### Web access

Use `listen` and `port` for native service binding or the host mapping above. The default is loopback. For a LAN display, bind to a reachable LAN address and allow the web port only on the intended network. The built-in server has no login or HTTPS. Use a trusted network or a protected proxy. Set `diagnostics_networks` to allowed source CIDRs to protect `/stats.html`, `/messages.html` and their APIs. An empty list permits all dashboard clients. The server uses the TCP peer address and ignores forwarded headers. Verify the source address seen behind NAT or a proxy.

The graph updates every five seconds using local data. It shows browser-local time and the age of each live reading. Hover, tap or use the arrow keys to inspect values. The default is [live detail for six hours](http://127.0.0.1:8080/?view=live&duration=360). Other examples include [30 minutes](http://127.0.0.1:8080/?view=live&duration=30), [daily averages at five-minute resolution](http://127.0.0.1:8080/?view=average&duration=1440) and [three-day overlay](http://127.0.0.1:8080/?view=overlay&duration=4320). Use Custom for any positive whole number of minutes. Invalid settings fall back independently. The window is clipped to retained history.

Click a legend item below the graph to hide or restore it. You can also tab to it and press Space or Enter. Hidden items are crossed out and excluded from the scale and tooltip. The URL updates as you click, so you can bookmark the selection. It carries across time windows and graph views. The readings above the graph and the full-screen displays stay unchanged.

Use [`?show=SCM+TED`](http://127.0.0.1:8080/?show=SCM+TED) for just the rolling SCM+ line and TED Pro. Join names with `+` in any order. The other names are `HELD` for dotted SCM+ readings, `EMPORIA`, `AVERAGE` for the five-minute average, `IDM` for recovery and `NODATA` for gap shading and labels. Only items available in the selected view can appear. For example, [`?view=overlay&show=SCM+HELD+AVERAGE+IDM`](http://127.0.0.1:8080/?view=overlay&show=SCM+HELD+AVERAGE+IDM) includes all four radio traces. Use `show=none` to hide everything or remove `show` to restore all items.

### Live power

The dashboard shows SCM+ power by default. With multiple sources, the readings above all three graph views match the line colors. [TED Pro](#optional-ted-pro) is blue, [Emporia Vue](#optional-emporia-vue) is purple and SCM+ is red. Each has its own timestamp and status. Only fresh, successful Emporia readings appear above the graph. The wall display, Printed City and Marble Machine use the first available live reading in this order — TED Pro, Emporia, then SCM+.

Set `live_average_seconds = 300` in the monitor TOML file for a five-minute rolling average (the default). Use a positive whole number of seconds. The environment override is `AMR_LIVE_AVERAGE_SECONDS`, or `LIVE_AVERAGE_SECONDS` in the Compose `.env` file. Restart the service to apply changes. The same database works with a different window.

Each accepted SCM+ reading ends a new window. The mean weights each pair's kW by the seconds it covers, counting only the overlapping portion of the oldest pair. During startup the mean uses the time observed so far. Unchanged counters still contribute elapsed time.

- **Held** means the whole rolling window was flat. The last positive estimate stays visible, with a dotted line on the graph. Without a prior positive estimate the display shows **Waiting**.
- **Zero** requires fresh SCM+ readings showing an unchanged counter for three full windows since the last increase or baseline (15 minutes by default). An increase immediately resumes the rolling calculation. Silence makes the reading stale. A timeout, reader restart or confirmed reset starts a new baseline.
- **Historical consumption** stays on fixed five-minute boundaries. Provisional energy uses the original SCM+ pairs. Valid IDM intervals replace estimates, including with measured zeroes. Held power never adds to energy totals.

### Optional TED Pro

To enable polling, edit the `[ted]` section in your monitor TOML file. Replace the example URL with the full HTTP or HTTPS URL that returns your device’s DashData XML. Use a positive interval in seconds. The default is 30.

```toml
[ted]
url = "http://ted.example.org/DashData"
interval_seconds = 30
```

For HTTP Basic authentication, add both entries to `secrets.toml` beside the monitor configuration. Omit both for a device that requires no login. Keep credentials out of the URL. Use HTTPS when supported and restrict HTTP to a trusted network.

```toml
ted_username = "your-username"
ted_password = "your-password"
```

Restart the monitor. It polls immediately on a separate thread. Check **Meter reception** on [diagnostics](http://127.0.0.1:8080/stats.html) for the active source, latest TED reading, age and last poll result. Leave the URL empty or omit the section to turn polling off. Offline replay and the Windows radio test launcher skip TED polling.

- The service reads instantaneous watts from `DashData/Now`. For example, `<DashData><Now>1487</Now></DashData>` gives 1.487 kW. A valid zero takes effect immediately. The SCM+ three-window rule applies only to counter readings.
- A failed request or invalid response preserves the last good reading until it is two polling intervals old (60 seconds by default). The displays then fall back to fresh Emporia power or the current SCM+ estimate, including a held estimate. If all sources are unavailable, the displays show a dash and park the animations. A successful poll restores TED.
- **Live detail** and **Overlay** plot TED Pro in blue alongside the red rolling SCM+ estimate. Hover, tap or use the arrow keys to compare both readings. Each blue step starts at a successful poll and ends at the next reading or at expiry. Gaps in TED reception leave the line blank. The five-minute average, wall peaks, energy totals and IDM history still use radio data.
- SQLite keeps successful TED samples for `retention_days`. History survives a restart, but the current display waits for a fresh poll before selecting TED again. The graph API returns the selected reading in `latest` and individual readings in `scm` and `ted_current`. The latter is `null` when TED is disabled. The graph steps are in `live` for SCM+ and `ted` for TED Pro. The `ted` field is `null` when the trace is disabled or the view omits it.
- When MQTT is enabled, successful polls publish numeric kW to `power/kw/ted`. Failed polls send nothing on that topic. Queued readings expire after two polling intervals. `power/kw` continues publishing SCM+ estimates even while the displays show TED.

### Optional Emporia Vue

The monitor can read the aggregate **Mains** channel from the Emporia cloud using [PyEmVue](https://github.com/magico13/PyEmVue). Polling is off by default. To install the optional dependency on Linux, run these commands from `rtlamr/python`.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-emporia.txt
```

Run the monitor with `.venv/bin/python monitor.py --config config/site.toml`. On Windows, create the environment with `py -3 -m venv .venv` and use `.\.venv\Scripts\python.exe` for both installation and startup. For Docker Compose, set `INSTALL_PYEMVUE=1` in `.env` and run `docker compose up -d --build monitor` after configuring the service.

Edit this section in the active monitor TOML file. Leave `device_id` empty to discover a single top-level Vue monitor. For multiple monitors, enter the desired monitor's serial number as a string.

```toml
[emporia]
enabled = true
interval_seconds = 60
device_id = ""
```

Add both credentials at the top level of `secrets.toml` beside the active monitor configuration. Limit read access to the service account. Keep this file out of version control.

```toml
emporia_username = "your-account@example.org"
emporia_password = "your-password"
```

Restart the monitor and check **Meter reception** on [diagnostics](http://127.0.0.1:8080/stats.html) for the last attempt and sample age. A missing package, invalid settings or a failed login leaves radio and TED collection running. Replay and the Windows radio test launcher skip cloud access.

- Every 60 seconds by default, the monitor requests the [last completed minute](https://github.com/magico13/PyEmVue/blob/master/api_docs.md#get-device-usage-timeseries) in UTC. For example, a poll at 14:32:15 reads 14:31:00–14:32:00. Multiplying 0.04 kWh by 60 gives 2.4 kW. Changing the poll interval leaves the one-minute measurement window unchanged.
- **Live detail** and **Overlay** draw a purple step over each measured minute. A measured zero is valid. Missing, incomplete, gap-filled or negative samples leave gaps. SQLite retains successful samples for `retention_days`. Five-minute consumption, peaks and energy totals still come from the radio.
- The reading expires two poll intervals after the measured minute ends, with a minimum lifetime of two minutes. A failed poll never extends it. After a restart, the current readout waits for a new successful poll. The graph API returns the fresh reading in `emporia_current` and the measured steps in `emporia`. Each is `null` when unavailable.
- With MQTT enabled, new readings publish kW to `power/kw/emporia`. A repeat poll of the same unchanged minute sends nothing. The SCM+ and TED topics remain independent.

### Meter messages

The bottom of `/stats.html` shows the latest IDM and SCM+ messages, newest first in each table. Both tables refresh every five seconds. Set `message_history_size` to a positive integer in the monitor TOML file to change the default of 10 rows per type. These recent lists stay in memory across reader reconnects and clear when the Python service restarts.

Each row shows the local receipt time and the complete JSON line from rtlamr. Recent and archived messages wrap after commas so copying a line preserves its text. Today's messages show only `hh:mm:ss` on a 24-hour clock. Earlier messages also show the date. Hover over a timestamp for the exact Unix time in seconds.

A red cell gives the reason for a rejection. Accepted messages have a blank reason, even if the service skipped individual IDM intervals. A suspected counter reset keeps its original rejection reason after a later reading confirms the reset. Lines without a recognizable IDM or SCM+ type count as discarded and have no table row.

Select **Browse all meter messages** below the tables to open [the archive](http://127.0.0.1:8080/messages.html). It shows 25 rows per page by default. Choose newest or oldest first, change the page size, or enter a case-insensitive substring of the raw line or rejection reason and select **Apply**. Paging excludes newer arrivals until you select **Refresh**.

SQLite stores every reader output line from this version onward, including duplicates, rejected reports and malformed input. The `raw_messages` table keeps the original bytes, receipt time, recognized type and rejection reason for `retention_days` (default 3). Replay uses an in-memory database. The archive survives normal service restarts. Protect the database and backups.

**Anyone with diagnostics access can read the full messages, including meter IDs**, through the diagnostics pages and `/api/stats` or `/api/messages`. Set `diagnostics_networks` if only some dashboard clients should see them. The graph API omits the message history.

### Full-screen wall display

Select **Full Screen** on the graph to keep the selected time range and open the wall display. Escape leaves browser full screen. **Dashboard** restores the previous view and range. Existing dashboard URLs still work.

For a Raspberry Pi already running Chromium in kiosk mode, point the browser directly at the monitor's address with `/?display=wall` appended. Use the monitor's reachable hostname in place of `127.0.0.1` if it runs on a different machine.

| Bookmark | Range |
| --- | --- |
| [Wall display](http://127.0.0.1:8080/?display=wall) | Last six hours |
| [Short display](http://127.0.0.1:8080/?display=wall&duration=60) | Last hour |
| [Day display](http://127.0.0.1:8080/?display=wall&duration=1440) | Last 24 hours |

The wall layout fills the available window on load and refresh without scrolling. Chromium's kiosk settings handle the browser controls. In a regular tab, use **Full Screen** to hide them.

- **Current power** uses fresh TED Pro readings, then Emporia, then the rolling SCM+ estimate. A dash and a status message replace the value when all readings are stale or unavailable.
- **Average** is the dashed line. It weights each five-minute average by the time it covers inside the window, including measured zeroes and recovered history. The blue area shows the trend of those averages. Missing time and unfinished intervals contribute no weight.
- **Live peak** is the highest rolling SCM+ estimate in the displayed range. The orange curve follows the highest estimates in each meter interval. Shorter surges can go undetected.
- **Coverage** appears beneath a figure when history is short or readings are missing. Shading marks gaps in live readings. An IDM recovery can restore the blue area while the orange line stays broken.

### Printed City

Select **Printed City** beside **Full Screen**, or point the Chromium kiosk at [http://127.0.0.1:8080/?display=city](http://127.0.0.1:8080/?display=city). Replace `127.0.0.1` with the monitor's hostname when the Pi runs only the browser. The city fills the window even when browser full screen is unavailable. Move the pointer, tap, or use Tab to reveal the controls. **Dashboard** or browser Back returns to the previous graph and range.

Read the skyline from left to right. The 12 finished lots cover the last hour, regardless of the dashboard range. The rightmost lot is the current five-minute print.

- Each roof shows average kW. A gold light marks the highest rolling SCM+ estimate when it reaches or exceeds that average. Roofs, lights and the active print share a scale that adjusts to demand.
- **Last 5 hours** shows the total kWh to one decimal place. Printed City calculates it when opened and again at the top of each local hour. For example, opening at 14:37 shows 09:37–14:37. At 15:00 the window changes to 10:00–15:00.
- The total uses IDM-confirmed and provisional five-minute intervals, prorating the first interval when necessary. Original SCM+ counter changes cover any remaining time, including the open interval. **Partial** flags gaps in the available history. A dash means no energy measurements are available. Live TED Pro, Emporia and rolling or held SCM+ power estimates do not contribute to the total.
- The nozzle follows the perimeter of the current level. It grows smoothly along the side walls and appears 20% larger at the front than at the back. Higher live power speeds up each lap. Only new SCM+ energy in the current five-minute interval adds floors.
- When printing begins, the city averages the previous hour’s available five-minute readings, including zeroes and recovered intervals. It uses a 2.5 kW reference for staging if the hour is empty or entirely zero. Each print keeps its reference through resizes and late IDM corrections.
- The clock tower starts with a wide base and narrows at 48% of a typical interval’s energy. For example, at a 2.5 kW reference, the tower starts above 100 Wh. Each landmark follows its own outline. When a print moves into history, the complete landmark fits the recorded height, even if only its base was printed.
- A platform marked **0** means measured zero. A barrier means the average is missing. A striped blue building shows a recovered average. A recovered average alone cannot establish a peak.
- A stale reading or lost connection clears current power and parks the nozzle. After the first successful refresh, the skyline keeps advancing on the meter's five-minute schedule even during an outage. Reconnection fills in available history.

One random building in each group of three is a Manchester landmark. Look for City Hall Plaza, Brady Sullivan Tower, Brady Sullivan Plaza, the flag tower, the wide office building with an overhanging roof, and the clock tower. Each appears once in random order before the printer starts choosing between the two seen least recently.

Only buildings with positive height count. A late reading that fills a gap takes the next turn. Each building keeps its design as it grows and moves into history. Reopening Printed City starts a new sequence.

The kiosk's local hour at launch sets the sky. The sun appears from 06:00 through 17:59 and the lunar landscape from 18:00 through 05:59. Both light the rounded summits and overlapping foothills behind the skyline. The position varies slightly between launches to distribute bright areas. Reload or reopen the city to select a new sky. A running session keeps its sky through clock changes and reconnections.

### Marble Machine

Select **Marble Machine** beside **Printed City**, or open [http://127.0.0.1:8080/?display=marbles](http://127.0.0.1:8080/?display=marbles) in Chromium. Replace `127.0.0.1` with the monitor’s hostname if it runs on another machine. The view fits the window without scrolling. Move the pointer, tap or press Tab to reveal the controls. After launching from the dashboard, **Dashboard** or browser Back restores the previous graph and range.

The hub shows the latest power in kW. The paddlewheel lifts one marble per scoop into the overhead pipe. Marbles fall through the pins into slots and return out of sight. The figures below the slots show the rate and energy per new marble. At 7.2 kW and 1 Wh each, two marbles fall every second. The animation estimates energy use from the selected power source between updates.

- **Right-hand gears.** The large gear turns at one RPM per kW of live power. At 2.5 kW it turns at 2.5 RPM, and the smaller gear turns at 5 RPM in the opposite direction. This pair tracks power through changes in the energy per marble.
- **Steel pins.** Each time the machine opens, five of the 26 pins are randomly chosen to be silver-colored steel. Marbles bounce slightly higher off those pins. Resizing keeps the same layout.
- **Scale changes.** Above five drops per second, the machine increases the energy per marble in steps of 1, 2, 5, 10, 20, 50 Wh and so on. It switches back when the smaller step would give four or fewer drops per second. For example, 1 Wh switches to 2 Wh above 18 kW and returns at 14.4 kW or below. The wheel can slow down as demand rises when the scale changes.
- **Stopped wheel.** A measured zero shows **0.0 kW** and resets the scale to 1 Wh. Waiting, stale or offline readings show a dash and retain the previous scale. In each case the wheel stops, the gears stay engaged and marbles already falling finish their paths. Motion resumes at the current rate without replaying missed drops.

## Measurement and recovery

- SCM+ pairs keep the counter with the reader's timestamp. The service records arrival separately. Energy is the count change times Wh per count divided by 1,000. Mean kW is kWh times 3,600 divided by elapsed seconds. Five-minute mean kW is kWh times 12. The example assumes one Wh per count for each message type.
- The first reading is a baseline. Repeated timestamps, reports closer than `duplicate_seconds`, wrong meters, delays beyond `max_delay_seconds`, invalid counts and implausible changes above `max_kw` are rejected. A second plausible low count confirms a reset. The lower reading becomes the baseline. Choose the ceiling for the site.
- After five valid spacings the timeout changes from 240 seconds to three times the median of the latest 20 valid spacings. At 30 seconds per report this is 90 seconds. The reader restarts after three full silent periods by default. Fresh IDM resets process silence independently. Recovery requires a fresh SCM+ pair, including unchanged counts.
- Five-minute windows use UTC end timestamps. Healthy pairs crossing a boundary contribute proportionally. Incomplete coverage stays missing. A gap change is recorded separately in `readings.unallocated_kwh`. Never add it to interval totals. Numeric zero is measured. Missing energy and power are SQL NULL and never published. Dashed blue identifies IDM recovery. Shading indicates no usable measurement for the displayed time.
- The [IDM time reference](https://github.com/bemasher/rtlamr-collect/blob/master/main.go#L72-L141) uses sixteenths of a second. The monitor subtracts the transmit offset from the reader time and checks the nearest configured boundary within `alignment_tolerance`. The newest differential comes first. A single full packet covers at most 47 windows. The interval counter wraps modulo 256. Outage-flagged windows are skipped. The first valid IDM confirmation wins. A late confirmation replaces an estimate while preserving live pairs.
- Reception gaps use the portion in each five-minute window, including silence at either edge. A fully observed silent period can report 300 seconds. Offline timing stays unknown. The raw count is the last available counter in the window or a supplied IDM last count. No counter is inferred for older recovered intervals.
- Retention defaults to 72 hours. Expiry runs every 30 seconds and includes pending uploads linked to expired intervals. SQLite can reuse freed space without reducing file size.

## Optional destinations

Copy `config/secrets.example.toml` to `config/secrets.toml` beside the selected TOML file. Restrict access to the monitor identity, for example with `chmod 600 config/secrets.toml` on Linux. Set only the credentials you need. Restart after changes. Do not put secrets in the image, command line or graph URL.

The example disables all four publishers. **An omitted section or an enabled destination with missing settings or credentials produces a warning and is skipped.** Explicitly disabled sections stay quiet. Skipped targets have no worker and receive no new work. Existing pending work remains until re-enabled or expired. Diagnostics show a sanitized reason. Unreadable or invalid secrets make credentials unavailable. A syntactically invalid main TOML file still needs fixing before startup.

| Section | Required for sending | Format |
| --- | --- | --- |
| `mqtt` | Broker host, port, TLS switch, `mqtt_username`, `mqtt_password` | `power/kw` carries rolling SCM+ kW, including held values and confirmed zeroes. `power/kw/ted` carries instantaneous TED kW and `power/kw/emporia` carries one-minute Mains kW when available. `power/kwh` is sent once for the latest completed usable interval. No historical replay or corrections. |
| `influx` | Same MQTT broker settings and credentials, independent of `mqtt.enabled` | `timeseries/power` carries only `power,where=psnh,type=amr kwh=0.10,kw=1.20 1767225900000000000` for the example ending 2026-01-01 00:05 UTC. |
| `iotplotter` | Feed ID and `iotplotter_key` | [HTTPS API](https://iotplotter.com/docs/). Automatic mode uses epoch,metric,value CSV for one interval and timestamped JSON for multiple intervals. Metrics are `Consumption`, `kWh`, `kW`, `SecondsSinceLast`. |
| `thingspeak` | Channel ID and `thingspeak_key` | [HTTPS bulk JSON](https://www.mathworks.com/help/thingspeak/bulkwritejsondata.html) with unique UTC `created_at`. Fields 1–4 hold raw count, kWh, kW and longest reception gap in seconds. |

Use TLS on the broker when sending credentials across a network. Set the matching TLS port. Each MQTT publish uses a clean MQTT 3.1.1 session and waits for a QoS 1 acknowledgement. Primary numeric messages use a bounded memory queue and drop stale items. A failed primary message is not replayed. The three timestamped destinations use separate durable ledgers and workers. They wait up to `confirmation_seconds` (900 by default) from the **interval end** for IDM. Confirmed rows are eligible immediately. Each worker persists its attempt before sending and waits at least its own `spacing` (300 seconds by default), including after failure or restart. The latest value is read at dispatch. Unknown raw or gap fields are omitted.

For InfluxDB, enable `batch` only after confirming the bridge accepts multiline points with original timestamps. Enable `replace` only after verifying correction support. Both default off. IoTPlotter also accepts `mode = "json"`, `"csv"` for verified multi-timestamp CSV, or `"single"` for latest-only CSV. Non-batching sends use the latest eligible interval and keep older readings local. Batches contain up to 960 intervals in chronological order. Completed deliveries are remembered. A crash after remote acceptance but before the local commit can still cause a retry. Confirm ingestion on the receiving system.

## Backup, recovery and rollback

For an online snapshot use the SQLite backup API on the host, adjusting the path for your mount and choosing a new backup filename.

```sh
python3 -c "import sqlite3; s=sqlite3.connect('file:data/amr.sqlite3?mode=ro',uri=True); d=sqlite3.connect('amr-backup.sqlite3'); s.backup(d); d.close(); s.close()"
```

To restore, stop the monitor, preserve the old directory including WAL and journal files and put the backup in a **fresh** writable directory as `amr.sqlite3`. Point `DATA_DIR` there and verify history, pending uploads and last attempts. A snapshot predating a successful upload cannot know about that delivery. Check the receiving system before resuming uploads.

Keep the existing Perl script during validation. Record the UTC switch time. Power subscribers should move to `power/kw` and InfluxDB `kw`. Earlier data labelled kWh may represent kW. Leave it intact. To roll back, stop this service and its local radio, restart the previous radio if required, then start the old script once. Keep the SQLite directory. Never run two readers against the same device.

See [verification and installation checks](VERIFICATION.md) before switching the display or publishers.
