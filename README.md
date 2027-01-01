[![AGPLv3 License](https://img.shields.io/badge/license-AGPLv3-blue.svg?style=flat)](http://choosealicense.com/licenses/agpl-3.0/)

### Purpose

Utilities often use "smart meters" to optimize their residential meter reading infrastructure. Smart meters transmit consumption information in the various ISM bands allowing utilities to simply send readers driving through neighborhoods to collect commodity consumption information. One protocol in particular: Encoder Receiver Transmitter by Itron is fairly straight forward to decode and operates in the 900MHz ISM band, well within the tunable range of inexpensive rtl-sdr dongles.

This project is a software defined radio receiver for these messages. We make use of an inexpensive rtl-sdr dongle to allow users to non-invasively record and analyze the commodity consumption of their household.

There's now experimental support for data collection and aggregation with [rtlamr-collect](https://github.com/bemasher/rtlamr-collect)!

### Requirements

- GoLang >=1.21 (Go build environment setup guide: http://golang.org/doc/code.html)
- rtl-sdr
  - Windows: [pre-built binaries](https://ftp.osmocom.org/binaries/windows/rtl-sdr/)
  - Linux: [source and build instructions](http://sdr.osmocom.org/trac/wiki/rtl-sdr)

### Install

**Installing on a Pi?** Follow the [Raspberry Pi OS (Raspbian) Trixie guide](#raspberry-pi-os-raspbian-trixie) below to build this fork and optionally run its [power monitor](python/README.md).

The following command installs the upstream Go receiver alone.

```bash
go install github.com/bemasher/rtlamr@latest
```

The command above will add the binary to `$HOME/go/bin/`, or if `$GOPATH` is set, `$GOPATH/bin/`.

To run the rtlamr binary from any directory, ensure the directory containing the binary is in your `PATH` ([more info](https://superuser.com/questions/284342/what-are-path-and-other-environment-variables-and-how-can-i-set-or-use-them)).

### Usage

See the wiki page [Configuration](https://github.com/bemasher/rtlamr/wiki/Configuration) for details on configuring rtlamr.

Running the receiver is as simple as starting an [`rtl_tcp`](https://osmocom.org/projects/rtl-sdr/wiki/Rtl-sdr) instance and then starting the receiver:

```bash
# Terminal A
$ rtl_tcp

# Terminal B
$ rtlamr
```

The animation below shows an example of starting rtlamr along with the successful capture of an ERT message.
![Animation of output when starting rtlamr](assets/run_rtlamr.gif)  

---

For a remote spectrum server, see the [SSH forwarding example](#firewall-and-remote-access). If connecting directly over a private network, use `-a` on `rtl_tcp` to select the listening address and `-server=HOST:PORT` on `rtlamr`.

### Raspberry Pi OS (Raspbian) Trixie

Use one Pi, an RTL2832U USB receiver such as the RTL-SDR Blog V4 and an antenna for the 900 MHz band. The radio server (`rtl_tcp`) reads the dongle and the Go receiver (`rtlamr`) decodes the samples. Both run on the Pi. **No inbound firewall rules are needed for local use.**

Steps 1–3 get the command-line receiver working. Steps 4–5 start either the Go receiver or the Python power dashboard at boot. The dashboard can also [publish to IoTPlotter and ThingSpeak](#6-publish-to-iotplotter-and-thingspeak-optional). For a headless Pi or a separate display, see [firewall and remote access](#firewall-and-remote-access).

#### 1. Prepare the Pi

Use [Raspberry Pi Imager](https://www.raspberrypi.com/documentation/computers/getting-started.html) to write **Raspberry Pi OS Lite (Debian 13, Trixie)** to a microSD card. Use 64-bit on a Pi 4 or 5, or 32-bit on an ARMv7 Pi. Choose the desktop image if the Pi will also run a browser.

Set a hostname, username, password and time zone. Connect Ethernet or configure the Wi-Fi country and credentials. For headless setup, enable SSH with your public key. Boot with a suitable power supply.

Log in locally or with `ssh youruser@yourpi.local` using the names you chose. If the hostname doesn't resolve, use the Pi's IP address from your router. Run the following commands in Bash on the Pi. Check for `trixie` and either `arm64` or `armhf`.

```bash
grep VERSION_CODENAME /etc/os-release
dpkg --print-architecture
```

[Update the OS](https://www.raspberrypi.com/documentation/computers/os.html), install the tools and create a non-login account for the radio.

```bash
sudo apt update
sudo apt full-upgrade
sudo apt install ca-certificates git golang-go rtl-sdr usbutils iproute2 python3 curl nano
sudo timedatectl set-ntp true
getent group plugdev || sudo groupadd --system plugdev
sudo useradd --system --user-group --groups plugdev --shell /usr/sbin/nologin rtlradio
sudo reboot
```

#### 2. Check USB access

Reconnect, attach the antenna and plug in the dongle. Check that the clock is synchronized before recording readings. [Trixie's udev rules](https://sources.debian.org/src/rtl-sdr/2.0.2-2/debian/librtlsdr0.udev) grant the `plugdev` group access. Test as the same unprivileged account that will run the radio.

```bash
timedatectl status
lsusb
id rtlradio
sudo -u rtlradio rtl_test -d 0
```

Look for the tuner name and a running sample test. **Press Ctrl+C** after a few seconds to release device 0. If the test works, go to step 3.

<details>
<summary>If the USB test fails</summary>

  - **Device missing or access denied** — Check the power supply, USB connection and `lsusb` output. Check `/usr/lib/udev/rules.d/60-librtlsdr0.rules` for the dongle's vendor and product IDs. Run `sudo udevadm control --reload-rules`, unplug and reconnect the dongle, then retry.
- **Device busy or `usb_claim_interface error -6`** — Stop other SDR programs and check `lsusb -t`. [Trixie's RTL-SDR library](https://sources.debian.org/src/rtl-sdr/2.0.2-2/debian/rules) normally detaches the DVB driver automatically. If `dvb_usb_rtl28xxu` still claims the receiver, the following fallback disables automatic loading for **all TV tuners using that driver**. Use it only on a dedicated Pi.

```bash
echo 'blacklist dvb_usb_rtl28xxu' | sudo tee /etc/modprobe.d/rtlamr.conf
if command -v update-initramfs >/dev/null; then sudo update-initramfs -u -k all; fi
sudo reboot
```

After reboot, repeat the USB test and stop it before continuing. To undo the blacklist, remove `/etc/modprobe.d/rtlamr.conf`, repeat the initramfs update and reboot.

</details>

#### 3. Build this fork and verify reception

Build from the repository root with [Trixie's Go compiler](https://packages.debian.org/trixie/golang-go) and the included dependencies. The module name in `-version` still says `github.com/bemasher/rtlamr`.

```bash
cd "$HOME"
git clone https://github.com/Kv603/rtlamr.git
cd "$HOME/rtlamr"
go version
CGO_ENABLED=0 go build -mod=vendor -o rtlamr .
sudo install -m 0755 rtlamr /usr/local/bin/rtlamr
/usr/local/bin/rtlamr -version
```

Start the radio on loopback and enable it at boot. Only one client can use this stream at a time.

```bash
sudo tee /etc/systemd/system/rtlamr-radio.service >/dev/null <<'EOF'
[Unit]
Description=RTL-SDR sample server

[Service]
User=rtlradio
ExecStart=/usr/bin/rtl_tcp -a 127.0.0.1 -p 1234 -d 0
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now rtlamr-radio.service
ss -ltn 'sport = :1234'
```

If `ss` doesn't show `127.0.0.1:1234`, repeat it after a few seconds and check `sudo journalctl -u rtlamr-radio -b -n 30`. Once the radio is listening, scan for common meter types for two minutes.

```bash
/usr/local/bin/rtlamr -server=127.0.0.1:1234 -msgtype=scm,scm+,idm -format=json -duration=2m
```

The `rtl_tcp` log line with `GainCount` confirms the connection. JSON records confirm reception. Match `ID` (SCM), `EndpointID` (SCM+) or `ERTSerialNumber` (IDM) to your meter label. Keep the output private. If no records appear, try a longer duration, reposition the antenna and check the [message type](#message-types).

For manual use, run the same command with `-filterid=12345678` using your meter ID. Omit `-duration` to run until Ctrl+C. **Stop the manual reader before starting a service.**

#### 4. Choose a reader for unattended use

Create a separate account for the reader. Only the radio account needs USB access.

```bash
sudo useradd --system --user-group --shell /usr/sbin/nologin rtlamr
```

**Go only** — Skip to step 5. Replace the Python `ExecStart` line there with the following line, substituting your message type and meter ID. Readings go to the system journal.

```ini
ExecStart=/usr/local/bin/rtlamr -server=127.0.0.1:1234 -msgtype=scm+,idm -filterid=12345678 -format=json
```

**Power dashboard** — The monitor starts its own Go reader. **SCM+** supplies rolling power estimates and **IDM** confirms five-minute energy history. Optional [TED Pro](python/README.md#optional-ted-pro) and [Emporia Vue](python/README.md#optional-emporia-vue) readings appear on the graph and have separate MQTT topics, `power/kw/ted` and `power/kw/emporia`. Only Emporia requires an extra Python package. To check the web interface without live readings, try the [sample replay](python/README.md#try-it-without-a-radio) and stop it before starting the service.

```bash
cd "$HOME/rtlamr"
sudo install -d -m 0755 /opt/rtlamr
sudo cp -R python/monitor.py python/amr python/web /opt/rtlamr/
sudo install -d -m 0750 -g rtlamr /etc/rtlamr
sudo install -m 0640 -g rtlamr python/config/monitor.toml /etc/rtlamr/site.toml
sudo nano /etc/rtlamr/site.toml
```

Edit the existing keys **above the first section heading**. Replace the example ID with your decimal endpoint ID without leading zeros. Leave publishers disabled during setup. Save with Ctrl+O, Enter, then exit with Ctrl+X.

```toml
meter_id = 12345678
reader = "/usr/local/bin/rtlamr"
server = "127.0.0.1:1234"
database = "/var/lib/rtlamr/amr.sqlite3"
listen = "127.0.0.1"
port = 8080
diagnostics_networks = ["127.0.0.1/32"]
```

[Verify the meter scales and timing](python/VERIFICATION.md#installation-and-cutover) before relying on the readings. The example assumes one Wh per count. Changing `meter_id`, `wh_per_count`, `idm_wh_per_count` or `interval_offset` requires a fresh database filename. Keep the old file for its history.

For **Emporia Vue** only, install `python3-venv`, run `sudo python3 -m venv /opt/rtlamr/.venv` and then `sudo /opt/rtlamr/.venv/bin/python -m pip install -r python/requirements-emporia.txt` from the checkout root. Follow the [Emporia configuration steps](python/README.md#optional-emporia-vue) using `/etc/rtlamr/site.toml` and `/etc/rtlamr/secrets.toml`. Make the secrets file readable by the `rtlamr` service account. In step 5, replace `/usr/bin/python3` in `ExecStart` with `/opt/rtlamr/.venv/bin/python`.

#### 5. Start one reader at boot

Run `sudo nano /etc/systemd/system/rtlamr.service` and save this unit. Keep the Python command for the dashboard or substitute the Go command from step 4.

```ini
[Unit]
Description=Meter reader
Wants=rtlamr-radio.service
After=rtlamr-radio.service time-sync.target

[Service]
User=rtlamr
StateDirectory=rtlamr
StateDirectoryMode=0750
WorkingDirectory=/var/lib/rtlamr
ExecStart=/usr/bin/python3 -B -u /opt/rtlamr/monitor.py --config /etc/rtlamr/site.toml
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Check the unit files, enable the reader and inspect both logs.

```bash
sudo systemd-analyze verify /etc/systemd/system/rtlamr.service /etc/systemd/system/rtlamr-radio.service
sudo systemctl daemon-reload
sudo systemctl enable --now rtlamr.service
sudo systemctl status rtlamr-radio rtlamr --no-pager
sudo journalctl -u rtlamr-radio -u rtlamr -b -n 30 --no-pager
```

Systemd creates `/var/lib/rtlamr` writable by the reader. For the dashboard, run `curl -fsS http://127.0.0.1:8080/api/stats` or open [diagnostics](http://127.0.0.1:8080/stats.html). Look for a running reader and increasing valid SCM+ counts. The [graph](http://127.0.0.1:8080/) shows [rolling power](python/README.md#live-power) after the first counter increase or three unchanged windows. Diagnostics link to the [raw message archive](python/README.md#meter-messages). The web server can respond while the reader is retrying.

- **Verify startup** — Run `sudo reboot`, reconnect and check `systemctl is-active rtlamr-radio rtlamr`. Expect two `active` lines. Check for fresh readings in the journal or dashboard and confirm any dashboard history survived.
- **Change settings** — After editing `site.toml`, run `sudo systemctl restart rtlamr`. After editing a unit, run `sudo systemctl daemon-reload` before restarting it.
- **Retest manually** — Run `sudo systemctl stop rtlamr` first. Stop `rtlamr-radio` too for `rtl_test`. After the test, `sudo systemctl start rtlamr` brings both services up.

#### 6. Publish to IoTPlotter and ThingSpeak (optional)

Once the Python dashboard shows accurate readings, enable either or both destinations. For [IoTPlotter](https://iotplotter.com/docs/), use the feed ID and its matching API key. For [ThingSpeak](https://www.mathworks.com/help/thingspeak/bulkwritejsondata.html), use the channel ID and the **Write API Key** from that channel's **API Keys** tab.

**Store the keys** in `/etc/rtlamr/secrets.toml` beside `site.toml`. These commands preserve existing credentials and give the `rtlamr` group read access. Only root can edit the file.

```bash
sudo touch /etc/rtlamr/secrets.toml
sudo chown root:rtlamr /etc/rtlamr/secrets.toml
sudo chmod 0640 /etc/rtlamr/secrets.toml
sudo nano /etc/rtlamr/secrets.toml
```

Add or update these top-level keys above any section headers. Replace the placeholders with your keys and omit any unused key. Keep the file out of Git.

```toml
iotplotter_key = "YOUR_IOTPLOTTER_API_KEY"
thingspeak_key = "YOUR_THINGSPEAK_WRITE_API_KEY"
```

**Enable publishing** with `sudo nano /etc/rtlamr/site.toml`. Edit the existing sections, replacing the example IDs with your numeric IDs. Leave `enabled = false` for any unused destination.

```toml
[iotplotter]
enabled = true
feed = "123456789"
spacing = 300
mode = "auto"

[thingspeak]
enabled = true
channel = "1234567"
spacing = 300
```

Both publishers use outbound HTTPS (TCP 443) to `iotplotter.com` and `api.thingspeak.com`. No inbound firewall rule is needed.

**Verify access and restart** after changing either file.

```bash
sudo -u rtlamr test -r /etc/rtlamr/secrets.toml && echo "Secrets file is readable"
sudo systemctl restart rtlamr
sudo journalctl -u rtlamr -b -n 30 --no-pager
```

On [diagnostics](http://127.0.0.1:8080/stats.html), check **Publishing** for **On** and a **Last success** time for each enabled service. A missing key or invalid ID causes the monitor to skip that destination and log a warning. The example spaces attempts at least 300 seconds apart. A completed interval can wait up to 15 minutes for IDM confirmation before it becomes eligible for upload.

#### Firewall and remote access

Keep `rtl_tcp` on `127.0.0.1:1234`. Neither the radio nor the dashboard authenticates clients. Do not forward either port from the internet.

**SSH tunnel** — Only SSH (normally TCP 22) needs to reach the Pi. Run this on your computer, leave the tunnel open and visit [the dashboard](http://127.0.0.1:8080/) there.

```bash
ssh -N -L 127.0.0.1:8080:127.0.0.1:8080 youruser@yourpi.local
```

For a remote Go receiver, stop the Pi's reader, leave the radio running and substitute `127.0.0.1:1234:127.0.0.1:1234` in the tunnel command. Run `rtlamr -server=127.0.0.1:1234` on your computer.

**Optional direct LAN display** — The dashboard uses plain HTTP. Restrict TCP 8080 **before** changing the bind address. This [UFW example](https://www.raspberrypi.com/documentation/security/ufw.html) assumes a fresh Pi. If a firewall already manages the Pi, add equivalent rules there.

On the Pi, replace `192.168.1.50` with the trusted display's reserved IP. When run from an SSH session, this block also allows the current SSH client address and server port. From a local console, add an equivalent SSH rule manually if you need remote administration.

```bash
sudo apt install ufw
sudo ufw default deny incoming
sudo ufw default allow outgoing
if [[ -n "$SSH_CONNECTION" ]]; then
    read -r admin_ip client_port pi_ip ssh_port <<< "$SSH_CONNECTION"
    sudo ufw allow proto tcp from "$admin_ip" to any port "$ssh_port"
fi
sudo ufw allow proto tcp from 192.168.1.50 to any port 8080
sudo ufw show added
```

Verify the SSH rule first to avoid locking yourself out. Reserve the admin address in DHCP or adjust the rule if it changes. Keep console access available and test a second SSH login after enabling the firewall.

```bash
sudo ufw enable
sudo ufw status verbose
```

1. Confirm UFW is active with incoming connections denied by default. Set `listen = "0.0.0.0"` in `/etc/rtlamr/site.toml`, keep diagnostics on loopback and run `sudo systemctl restart rtlamr`.
2. Check `ss -ltn` for `0.0.0.0:8080` and `127.0.0.1:1234`. Open `http://yourpi.local:8080/` on the display, substituting the Pi's hostname or LAN IPv4 address from `hostname -I`. The graph should load and `/stats.html` should return 403 there. Other LAN clients should be blocked.
3. To revert, restore `listen = "127.0.0.1"`, restart the reader and delete the display rule with `sudo ufw delete allow proto tcp from 192.168.1.50 to any port 8080` using the same IP.

If outbound traffic is restricted, allow DNS (UDP/TCP 53), NTP (UDP 123), APT and GitHub (TCP 80/443). [Optional publishers](python/README.md#optional-destinations) connect outbound to the configured MQTT broker or HTTPS APIs. They require no inbound rules.

### Message Types

The following message types are supported by rtlamr:

- **scm**: Standard Consumption Message. Simple packet that reports total consumption.
- **scm+**: Similar to SCM, allows greater precision and longer meter ID's.
- **idm**: Interval Data Message. Provides differential consumption data for previous 47 intervals at 5 minutes per interval.
- **netidm**: Similar to IDM, except net meters (type 8) have different internal packet structure, number of intervals and precision. Also reports total power production.
- **r900**: Message type used by Neptune R900 transmitters, provides total consumption and leak flags.
- **r900bcd**: Some Neptune R900 meters report consumption as a binary-coded digits.

### Compatibility

Currently the only tested meter is the Itron C1SR and Itron 40G. However, the protocol is designed to be useful for several different commodities and should be capable of receiving messages from any ERT capable smart meter.

Check out the table of meters I've been compiling from various internet sources: [ERT Compatible Meters](https://github.com/bemasher/rtlamr/blob/master/meters.md)

User provided, but otherwise unverified compatible meters: [Google Sheets](https://docs.google.com/spreadsheets/d/1lTeHkk7rwFfq0joMWngrhnJA2nXAk4m82eApVaAKfhw/edit?usp=sharing)

Look for an FCC ID label on your meter, it should identify the two-digit commodity or endpoint type and the eight- or ten-digit endpoint ID of your meter: `## ########[##]`. Below are a few examples:

![Example FCC Label (1)](assets/fcc_label_01.png)
![Example FCC Label (2)](assets/fcc_label_02.png)
![Example FCC Label (3)](assets/fcc_label_03.png)

### Sensitivity

Using a NooElec NESDR Nano R820T with the provided antenna, I can reliably receive standard consumption messages from ~300 different meters and intermittently from another ~600 meters. These figures are calculated from the number of messages received during a 25 minute window. Reliably in this case means receiving at least 10 of the expected 12 messages and intermittently means 3-9 messages.

### Ethics

_Do not use this for malicious purposes._ If you do, I don't want to know about it, I am not and will not be responsible for your actions. However, if you find a clever non-evil use for this, by all means, share.

### Use Cases

These are a few examples of ways this tool could be used:

**Ethical**

- Track down stray appliances.
- Track power generated vs. power consumed.
- Find a water leak with rtlamr rather than from your bill.
- Optimize your thermostat to reduce energy consumption.
- Mass collection for research purposes. (_Please_ anonymize your data.)

**Unethical**

- Using data collected to determine living patterns of specific persons with the intent to act on this data, particularly without express permission to do so.

### License

The source of this project is licensed under Affero GPL v3.0. According to [http://choosealicense.com/licenses/agpl-3.0/](http://choosealicense.com/licenses/agpl-3.0/) you may:

#### Required:

- **Disclose Source:** Source code must be made available when distributing the software. In the case of LGPL, the source for the library (and not the entire program) must be made available.
- **License and copyright notice:** Include a copy of the license and copyright notice with the code.
- **Network Use is Distribution:** Users who interact with the software via network are given the right to receive a copy of the corresponding source code.
- **State Changes:** Indicate significant changes made to the code.

#### Permitted:

- **Commercial Use:** This software and derivatives may be used for commercial purposes.
- **Distribution:** You may distribute this software.
- **Modification:** This software may be modified.
- **Patent Grant:** This license provides an express grant of patent rights from the contributor to the recipient.
- **Private Use:** You may use and modify the software without distributing it.

#### Forbidden:

- **Hold Liable:** Software is provided without warranty and the software author/license owner cannot be held liable for damages.
- **Sublicensing:** You may not grant a sublicense to modify and distribute this software to third parties not included in the license.

### Feedback

If you have any questions, comments, feedback or bugs, please submit an issue.
