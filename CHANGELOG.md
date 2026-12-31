# Changelog

Every change to the Box Beacon product is recorded here, newest first.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and version numbers follow [Semantic Versioning](https://semver.org/):
MAJOR.MINOR.PATCH, where MAJOR breaks something for users, MINOR adds
features, and PATCH fixes bugs.

## [Unreleased]

## [2.4.6] - 2026-12-31

Box Beacon looks. Now it can assist too, when you want it to: updates that go in when you choose, and
are checked afterwards.

### Added

- **Update controller**, under **Assist** (paid edition): choose when your Windows PCs, Raspberry Pis and Linux
  machines are updated. Put each one in **Bronze, Silver, Gold or Platinum**. They go in that order, and each
  group has a week of the month, a day and its hours, every month.
- **Nothing is updated until it says yes itself.** Paste a line on a machine to allow it. From then on it
  doesn't update itself at other times. Box Beacon has no password for any of your machines, and can't
  send them a program or a command.
- **Repeat 2 weeks later**, a button on each machine for a second turn every month. It's on for Raspberry Pi and
  Linux, whose security updates come out on any day.
- **If one fails, everything stops**, and everyone who gets alerts is told why in plain words, with what to do and
  the lines from the machine's own log. It carries on when an admin clears the block, or accepts the risk
  and says why.
- **Checks afterwards**: did it go in, did it come back, and is it still well? As soon as it's back, an hour
  later, and the next working morning.
- **Patch report**: what every machine is missing, and the day and time it goes in. It says so if one would be
  later than the 14 days Cyber Essentials allows.
- **Working hours and time zones** for each place. Nothing starts or restarts while people are working.
- **A PC asks whoever is using it first.** They can start it, or press **Not for 8 hours**. You choose how long and
  how often. After that it says when it has to restart.
- **Hold** one update everywhere, **send one early**, or **pause** everything with one button.

### Fixed

- Something that makes no sense in "Who to call" or when adding a person gets a clear refusal. It used to
  be an error.
- "Quiet until" on a device's page is as wide as its words again.

## [2.4.5] - 2026-12-30

Connect an AI assistant when you want one to work something out for you.

### Added

- **AI assistants**, in Settings: let the assistant you already use look at your logs, readings,
  events, issues, switches and internet record, and ask it why something happened. It works with any
  that can use an MCP server. **Nothing is connected until you connect it**, and you choose for how
  long: an hour, a day, a week, or until you press **Stop**. Next time is one press of **Connect**.
- **Nothing to copy but the address**: paste it into your assistant, and it brings you back to Box Beacon
  to sign in and say yes. Assistants that would rather have a key can have one.
- **It can only look.** It can't change, switch, restart or delete anything. It's never told passwords,
  keys, hardware addresses, who uses Box Beacon or the wall screen's address, and the page lists what
  it has looked at.
- **What's unusual?** An assistant can have the last few hours of every graph compared with the same
  hours on the seven days before, so it finds things that are odd before they're a problem.

### Fixed

- A name with half an emoji in it, which some programs send, could stop a change being saved. It's now
  kept, with a question mark in its place.

## [2.4.4] - 2026-12-29

Smart plugs, lights and heating by the names you gave them, with whether they're on, and a
plan of your building with everything in its room.

### Added

- **Names, and what's on.** Box Beacon reads the names of smart things and whether they're on,
  what they're using, and when they were last switched. If you have Home Assistant connected, it
  takes everything from there, rooms included. If you don't, it asks the things themselves:
  Shelly and older Kasa plugs tell it straight away, a Philips Hue Bridge wants its button
  pressed once, and Meross, Tapo and newer Kasa want you to sign in once. **IoT → Makes** has all
  of them. It only looks: to switch something, use its maker's app.
- **The Building page**: a plan of each floor, with your smart things, computers, switches,
  cameras and printers in their rooms. A room with a light on is yellow. Press anything to see how
  it has been, or a room to see what's in it.
- **The plan makes itself**, from the rooms in Home Assistant or the Hue app, and from names like
  "Kitchen radio". **Shape** is where you draw it the way it is: start from an oblong, an L, a T or a
  U, drag the rooms about, or put a photo of your fire plan underneath and draw over it.
- **Not placed yet** lists what Box Beacon couldn't put in a room, with its best guess where it has
  one, such as the label on the port it's plugged into. What you say always wins.
- **The wall screen can take turns with the building**: a minute of the usual picture, then a
  minute of each floor. It's off until you switch it on, in **Settings → Wall screen**.
- **Left on?** When something has been on for much longer than it ever is, like a fan heater after
  everyone has gone, it turns amber.

### Changed

- **The IoT pages** list everything with whether it's on, which room it's in, what it's using now,
  and a bar of the last 24 hours that's dark while it was on. **Spreadsheet** downloads the list.
- A smart plug or light goes by the name it has in its app, everywhere in Box Beacon. You can
  still rename it.

## [2.4.3] - 2026-12-28

Box Beacon runs on a Windows PC, from one file you double-click, and the wall screen shows
your whole network.

### Added

- **Box Beacon for Windows**: download `BoxBeacon-Setup.exe`, double-click it and press
  Install. There's no Docker and nothing else to fetch. It runs as a Windows service, so it
  starts with the PC before anyone signs in, under an account of its own that can do very
  little. It makes a password for you, steps round ports that are in use, starts watching
  your router and DNS, and opens the firewall on private and work networks only. It needs
  Windows 10 or 11, or Windows Server 2016 or newer.
- **Choose where it goes on Windows**: the program in one folder, and your settings and
  history in another, on any disk inside the PC. Box Beacon makes a folder of its own there
  and closes it, so nobody but an administrator can change the program or read the password.
- **It keeps itself up to date on Windows too**, with the same buttons in Settings. It only
  runs a download that's exactly the file that was published, and if a new version doesn't
  start, the one before it is put back.
- **For IT**: `BoxBeacon-Setup.exe /quiet` installs or updates it with no window, and
  `/remove /quiet` takes it away. Settings and history are kept unless you add `/everything`.
  `/folder=` and `/data=` say where it goes, the first time.

### Changed

- **The wall screen shows your network**, beside the circle: everything that's joined up, as a
  web with your main switch in the middle. Anything with a problem takes its colour, and always
  has its name. Under the web is the last 24 hours of the internet, DNS, your gateway, each
  switch and the Wi-Fi. It has no addresses, and still needs no login.
- **Current issues run along the bottom of the wall screen**, worst first, with how long each
  has lasted. Recent changes follow them. When nothing is wrong it stands still and says so.
- The wall screen makes less work for the computer that shows it, such as a Raspberry Pi. It
  also fits tall screens and phones better.
- If you show the wall screen in Home Assistant, a wide card suits it best now: try
  `aspect_ratio: 60%`.
- Settings, and the page that asks for a first password, say what to do on the kind of
  computer Box Beacon is running on.

### Fixed

- After an update, a browser that had the dashboard open could go on using parts of the version
  before until the page was refreshed by hand. Now it always uses the new ones.
- If the Box Beacon machine lost its power, the dashboard and the wall screen could show old
  news for several minutes. Now they say so within a minute.
- The internet record left out its first day between 11 pm and midnight in winter.
- The Updates page failed on Windows when a computer hadn't looked for updates for a while.

## [2.4.2] - 2026-12-27

Box Beacon installs with one line, and asks DNS servers a real question.

### Added

- **One line installs Box Beacon** on a Raspberry Pi or any 64-bit Linux computer:
  `curl -fsSL https://boxbeacon.co.uk/install | sudo python3 -`. It fetches Docker if it's
  missing, makes a password for you, steps round ports that are in use, starts watching your
  router and DNS, and switches on automatic updates. If it stops halfway, the same line
  carries on. Doing it by hand still works.
- **DNS servers are asked to look up a name**, as every PC and phone does, instead of only
  being checked for an open port. So AdGuard, Pi-hole or a router that's on but no longer
  finds anything goes red. Anything watched on port 53 gets this by itself.
- **Lost questions**, for DNS servers: how often one had to be asked twice in the last half
  hour. It goes amber at one in five, which usually means a poor cable or Wi-Fi.

### Fixed

- A DNS server is asked twice before it's called slow. One lost packet looked like an answer
  that took a whole second, and set off a warning.
- Box Beacon's own agent was shown as an unhealthy container, on machines where the dashboard
  uses a port other than 8080.

## [2.4.1] - 2026-12-24

Hearing about it in time when a certificate isn't renewed, and a name each for the dashboard
and the wall screen.

### Added

- **The wall screen has a name of its own.** Open it by one that your certificate covers, such
  as `wall.example.com`, and Box Beacon notices. You can also type one in **Settings → Wall
  screen**. The address there, and the code on **If it breaks**, always have it in.
- The guide says how to open Box Beacon by the same address on site and away: see
  [One address, at work and away](README.md#one-address-at-work-and-away).

### Changed

- The log says which certificate is in use each time Box Beacon starts, what it's for and
  until when.
- Messages, and the redirect addresses for Microsoft, use the name people open the dashboard
  by, and never the wall screen's.
- Port 443 is left out of addresses, as nobody types it.

### Fixed

- **Certificates** couldn't see when the one Box Beacon itself uses runs out, if the machine it
  runs on doesn't know its name. It's now read from the inside. If it isn't renewed, or its
  files can't be read, an issue opens and you're told.
- NAS units with certificates of their own no longer fill the log with warnings.
- Tapping the wall screen's https address selects it, as the page says.

## [2.4.0] - 2026-12-24

A page for every switch, messages on your phone, and the pages an office has to keep: what to
do if it breaks, a handover pack, Cyber Essentials, and a record of your internet connection.

**After updating:**

- **Who's that?** spends its first day learning what belongs on your network, so it says
  nothing until tomorrow.
- Dropouts are written down from now on. The speed is only tested once you choose how often,
  under **Internet → Connection**, because each test uses some of your data.
- **Email alerts**, in Settings, is now **Alerts**. What you'd set up is still there.
- Choose **Settings → Alerts → Add a phone** to get messages on yours.

### Added

- **A page for each switch.** Every switch opens on its own, with its front, what's plugged
  in, the port you press, and its readings, checks and events. They're listed under
  **Network → Switches**.
- **Switches added by hand are drawn too.** Things go in the port you give them, or in the
  next free one with a dashed cable when nobody knows. The page says **Manually added**, and
  leaves out the speed, traffic and power that can't be read.
- **Add something to this switch**: choose a device Box Beacon knows and it moves there, or
  type a name for something it can't see. **Which port is it in?** puts it in the right place.
- **Alerts on phones, in Microsoft Teams, in Slack, or sent to another program.** Phones use
  the free ntfy app, with nothing to sign up for: press **Add a phone** and scan a code. All
  of it is in **Settings → Alerts**, which was called Email alerts.
- **Who's that?** After a first day of learning what belongs there, Box Beacon tells you when
  something new joins your network, what it looks like and where it's connected. Say **It's
  ours**, or **Don't know it** to open an issue.
- **A backup when nobody responds.** Choose who's told if something critical waits 30 minutes
  without anyone taking it, commenting on it or muting it.
- **A record of your internet connection.** Every dropout is written down, with whether your
  own router was still there. Test the speed as often as you like, set it against what your
  provider promised, and print one page to send them. It's under **Internet → Connection**.
- **Reports**, a new heading in the menu. **This week** says what went wrong and what needs
  doing, in plain words, and can go by email every Monday. **Power cuts** says what went off,
  what came back and what didn't.
- **Battery backups (UPS)** are found by themselves when a NAS, a Pi or a Linux machine shares
  one, or when it has its own network card.
- **Too old**, under Maintenance: what its maker has stopped fixing, or soon will, with what to
  do about it. Windows, macOS, Ubuntu, Debian and Raspberry Pi OS are worked out by themselves.
  For a switch or a camera, look it up once and say what you found.
- **Cyber Essentials**, under Reports: what would stop you, what to check yourself, and the
  lists the form asks for, already counted.
- **If it breaks and I'm not here**: one page to print, with what to try and in what order, who
  to call, and what must never be switched off at the wall. The steps write themselves.
- **A handover pack** with everything the next person needs, and never a password.
- **Stickers.** Print one for a printer or an access point, and anyone who scans it can say
  what's wrong with it.
- **Port labels** to cut out and stick on a switch.
- **Write it down**, on a device's page: where it is, and what to know about it.
- **Two-step sign-in**, with any authenticator app, and recovery codes for a lost phone. Press
  **Sign-in** beside your name in the menu.
- **Change log**, in Settings: who changed what, who signed in, and wrong passwords.
- **Other programs**, in Settings: give a dashboard, a help desk or a script a key of its own.
  It can only look, at addresses that start with `/api/v1/`.
- **Your own certificate.** Put one that browsers trust already, from Let's Encrypt for example,
  in `config/certs`, and both https addresses use it: the dashboard's and the wall screen's.
  Nothing has to be installed on anybody's device. If its files can't be read, Box Beacon says
  which one and why, and never puts its own in their place.
- **IoT is always in the menu**, sorted by type and then by maker: Smart plugs, then Meross.
  Smart devices, phones and cameras that have been found but aren't watched yet have a place
  there too, with **Watch all** to start watching them.
- **"Full in about 9 days at this rate."** A disk that keeps filling gets a warning two weeks
  before it's full.
- **Spreadsheet** buttons on lists of devices, Issues, Updates, Switches and every graph.
- **Every device by name in the menu**, in gold, under its type. It works for access points,
  servers, printers, cameras and everything else, and for the containers on each machine.

### Changed

- **No more tabs on a device's page.** What's connected to it, its containers and what runs on
  it are all on the one page. Old links still work.
- **Password**, beside your name in the menu, is now **Sign-in**: your password and two-step
  sign-in in one place.
- An access point's or firewall's page uses the whole width, with what's connected first.
- **Switches** now lists every switch with a small picture, and its search looks through the
  ports of them all.
- A switch that only says which ports are in use now shows what's on it in those ports, with
  dashed cables, instead of in a sentence.
- **Show it inside another page**, for the wall screen: start an address with `https://` to allow
  only that exact one, or paste a finished `frame-ancestors` line.
- The address messages point to is chosen once for all of them, under **When to tell people**.
  The one you had for emails is kept.

### Fixed

- In New devices, **Add** and **Something else** did nothing until you'd opened Device types
  in Settings.
- "Uplinks" was printed above the case on small switches.
- A page opened from a link could be out of sight in the menu, below the bottom of the screen.
- Dates in the middle of a sentence had a small letter: "25 dec".

## [2.3.1] - 2026-12-24

A full security check. Every line of the code was read again, and a running copy was
attacked to see what gave way. These are the fixes.

**After updating:**

- Look at **Settings → Agents**. If the token your Pis and Linux machines use can be
  guessed, it says so there, and how to change it.
- This update takes a few minutes longer than most, because it fetches every library again.

### Security

- **Updates bring the security fixes for everything inside Box Beacon.** Each one is now
  built on the newest Python and libraries. Before, a copy kept the ones from the day it
  was installed. The Cloudflare tunnel that comes with Box Beacon is brought up to date as
  well, if you use it. The newest Python comes with the update after this one; to have it
  now, see [Updating by hand](README.md#updating-by-hand).
- **The login check** goes by the page that opens, not by the address a visitor sends. With
  an old enough web library, an odd address could have got past it. Box Beacon has always
  come with a newer one, but now it doesn't matter.
- **Guessing passwords.** Only 20 can be tried at the same moment, and the rest aren't
  looked at. A flood of them no longer slows the dashboard down for everyone else. Guesses
  at your current password, when you change it, are slowed down too.
- **Your browser runs nothing but Box Beacon's own scripts** in the dashboard. Names from
  your network are made safe before they're shown, and this is a second lock behind that.
- **The lines you paste** to add a computer check that the program they fetch wasn't changed
  on the way.
- **Saved keys and passwords** are only sent to the address they were saved for. If you
  change the address of UniFi, Home Assistant or a NAS, Box Beacon asks for the key or
  password again.
- **Signing in with Microsoft** only counts in the browser that started it.
- The example settings no longer have an agent token in them. Anyone could look that one up.
- The dashboard's scripts could be opened without a login, by way of an odd address. There's
  nothing private in them.
- There's a limit to how many devices, addresses and graphs agents can add.

### Fixed

- One agent with a badly formed report could stop the Overview, the wall screen and alerts
  for everyone, and restarting didn't help.
- One thing on the network that answered strangely could stop Find switches for the rest. On
  large networks, some switches it knew about weren't asked.
- An update that didn't work was slow to undo, and needed the internet. The version you had
  is now kept until the new one is answering, so going back takes seconds.
- A printer that says far too much can no longer fill its page.
- A switch's serial number keeps the zeros it starts with.
- "Add all" asked about the wrong number of devices when a NAS had several sockets.
- Requests that make no sense get an answer in words, in place of "Internal Server Error".

## [2.3.0] - 2026-12-24

Box Beacon now works out what nearly everything on your network is by itself, puts it in
the right place, and tells you in plain words what a problem means.

**After updating:**

- CCTV, and Phones and tablets, have menus of their own. They were part of Hardware.
  Planned downtime for all of Hardware still covers them.
- Things you added from New devices that weren't recognised, and went in Other, are looked
  at again. 3D printers, alarms and smart plugs move to their own lists.
- The containers on a machine show once its agent is on 2.3.0. Agents from 2.0.0 onwards
  update themselves.

### Added

- **Press an event to see what it means.** Any line in Recent changes, or in Errors and
  events, opens a box that says what happened in plain words, what to do about it, how
  long it lasted, how often it happens, and what else went wrong at the same time. An
  issue says what it means too.
- **IoT** in the menu: smart plugs, smart switches, lights, doorbells, alarms, heating,
  energy, speakers, TVs, hubs and appliances. Things of the same sort from one maker share
  a line, which opens to show each of them.
- **CCTV**, and **Phones and tablets**, in the menu.
- **Printers.** Anything whose type is Printers, on Wi-Fi or a cable, is asked how full its
  toner or ink is and what's wrong: a jam, an empty tray, an open cover. There's nothing to
  set up.
- **3D printers** as a type, with more than 350 models from 11 makes to choose from. The
  model comes from the name when it says so.
- **Docker containers**, listed under the machine they run on: in Software, on a tab of the
  machine's own page, and on the Map.
- **Connected devices**, a tab on every switch, access point and gateway: everything
  that's plugged into it or joined to it, with ports, addresses and speeds.
- **New devices in groups.** Everything found is under the menu's headings, with one line
  for each sort of thing from one maker. Add all, or Ignore all, does the lot at once.
- **Several networks** can be scanned, with a comma between them. If UniFi knows of one
  that isn't being looked at, a button adds it.
- Something whose address changes is followed to its new one.
- Help in Settings and the guide for when an email doesn't arrive.

### Changed

- **The Overview and the wall screen look the same**: five numbers along the top, the
  circle on the left, and what needs attention, the last 24 hours and recent changes on the
  right. The wall screen shows recent changes by name and colour only.
- Makers are looked up in the full public list of more than 30,000, which comes with Box
  Beacon. Nothing is asked of any website.
- Things without a name are called after what they are, such as "Hikvision camera 0c:22",
  in place of a hardware address.
- The Map shows names for the devices you watch, puts the main switch in the middle, and
  gives the maker and hardware address of anything you press.
- Smart plugs, lights, TVs and other things people switch off go grey when they stop
  answering, as computers and phones do. Alarms, heating and cameras still flash red.
- Up to 500 things can be watched with nothing installed on them. It was 200.

### Fixed

- A web page on your own network, such as AdGuard's, was drawn out on the internet on the
  Map. It's now on the machine that runs it.
- A NAS with several network sockets was shown several times.
- A password manager's button pushed part of Settings, Email alerts onto a line of its own.

## [2.2.0] - 2026-12-23

### Added

- **Switches of nearly any make.** Box Beacon finds the switches on your network and
  shows the front of each one, with a labelled cable in every port that's in use.
  Press a port for what's plugged in, its speed, power, VLANs, errors and traffic. It
  uses SNMP, for looking only. **Find switches** says what to press on any that don't
  answer yet, and simple ones that can't are added by hand.
- **The Map.** Your whole network as a spider's web: what's plugged into what, worked
  out from the switches and UniFi. When only you can know, it asks. Search it, press
  anything for what's behind it, and move anything that's wrong.
- **Updates**, under Maintenance: everything waiting to be updated on Windows PCs,
  Macs, Raspberry Pis, Linux machines, UniFi, QNAP, Home Assistant and switches. It
  puts security updates first and says how long each has waited and how to do it. Box
  Beacon never installs anything.
- The Windows, Mac, Raspberry Pi and Linux agents now say which updates their own
  system has found. They only read the list that's already there. Agents from 2.0.0
  onwards update themselves.
- An alert when a port on a switch is getting errors, which is nearly always a bad
  cable.

### Changed

- **Maintenance** now has two pages. **Downtime** is the one that was there before:
  the next 7 days, planned work and mutes.
- Planned downtime on a switch also covers everything behind it, but only for not
  answering. A disk that fails on a server while its switch restarts still alerts.
- Alerts use the Map to work out what a failed switch took with it, so one email
  covers all of it, whatever make the switch is.

## [2.1.0] - 2026-12-23

### Changed

- **A new typeface and a purple menu.** The dashboard, the sign-in page and the wall
  screen now use Chakra Petch. Its numbers are all the same width, so columns line up
  and addresses are easier to read.
- Every area in the menu now slides open to show its types, the way Cloud does, with
  how many need attention beside each. They replace the tabs above the lists.
- When Azure or AWS says it has been asked too often, that's shown as waiting, with
  the time it will be asked again, instead of as a problem for you to fix.
- When Box Beacon can't see an Azure subscription, it now names both roles the app
  needs, and says to search for the app by name: Azure doesn't list it until you do.
- The steps for sending email from one Microsoft 365 mailbox include a command
  smaller organisations usually need first.

### Fixed

- Azure could refuse to give costs because it had been asked too often. Box Beacon
  now gives its name with each question, as Microsoft asks programs to, and tries
  again after 5 minutes rather than an hour.

## [2.0.0] - 2026-12-23

The biggest change yet: a new look, a year of history, a small help desk, email
alerts, cloud costs, and agents that look after themselves.

**After updating:**

- Agents already on your Windows PCs, Raspberry Pis and Linux machines need **one
  last update by hand**. Settings, Agents lists them, with the line to paste on
  each. Names, history and certificates stay, and after that they update
  themselves. Until then they carry on as they are.
- Reload any wall screen once. From this version on they reload themselves.
- You sign in again, on a page of its own instead of the browser's box.

### Added

- **Agents keep themselves up to date.** After Box Beacon updates, one agent of
  each kind fetches its new version, checks it and tries it out, and the others
  follow once it works. If it doesn't, everything stays as it was and Settings,
  Agents says why. New versions only ever come from Box Beacon's official
  releases, never from the Box Beacon on your network. It can be switched off.
- **A new look.** A menu down the side, one list for each area with the worst
  first, and a page of its own for every device. The address of any page can be
  bookmarked or sent to someone, and Back works.
- **Graphs.** Every reading is kept, so a device's page can show any of them
  over 24 hours, 7 days, 30 days or a year.
- **History settings.** Every reading is kept for 30 days, using at most 30 GB,
  then one average a day for a year. Errors, events and issues are kept in full
  for a year. All of it can be changed in Settings, History.
- **Issues.** Anything wrong for 2 minutes opens an issue with its own story.
  Comment on it, choose who's looking after it, mute it or resolve it. If it's
  still broken an hour after it was resolved, or happens again within a week,
  it opens again marked Returned.
- **Mutes and maintenance.** Hold back alerts for up to 8 hours, or plan
  maintenance once, daily, weekly or monthly for a device, an area or
  everything. Checks carry on, and if something is still wrong afterwards
  you're told.
- **Email alerts** from a Microsoft 365 mailbox or any SMTP relay: one when
  something fails and one when it's back. Things that fail together come in one
  email, with whatever sits behind a failed switch listed under it.
- **Cloud storage and costs.** How much is in each Azure storage account and
  Amazon S3 bucket and how it's growing, checked every hour; and what Azure and
  AWS cost each day, on what, and where the month is heading, updated at 02:00.
  Set a monthly budget to be warned before it's passed. Connect accounts in
  Settings, Cloud, with keys that can only look.
- **Users and roles.** Give each person their own sign-in as an admin, a power
  user (issues, mutes and maintenance) or a reader. Until the first person is
  added, nothing changes.
- **Certificates.** When each website's certificate runs out, soonest first,
  turning amber with 14 days left and red with 3.
- **New devices.** Looks at your network, lists what isn't watched yet with its
  maker and a best guess at what it is, and takes you through adding it.
- **An agent for Mac**, encrypted and with a certificate for each Mac, like the
  Windows one.
- Raspberry Pis and Linux machines can be added with one line, from New devices.
- **Connected through.** UniFi says which switch or access point each device is
  on; for anything else, choose it on the device's page.
- Offline, in grey: a PC, laptop, phone or tablet that is switched off or away
  now goes light grey instead of flashing red. It isn't counted as a problem,
  keeps its last readings, and says how long it has been off. Servers, Pis,
  storage and network kit still flash red.
- A new device type, **Mobiles**, for iPhones, iPads, Android phones and
  tablets. **Phones** is now called **Desk phones**, and still flashes red.
- PCs, laptops and servers watched by a ping are now recognised by their name.

### Changed

- **Much less traffic.** Agents only speak when something has changed, or every
  2 minutes to say they're still there; until then Box Beacon takes the last
  thing they said as still true. The dashboard and the wall screen are sent
  compressed, about 7 times smaller, and a page nobody is looking at stops
  asking.
- Settings, Agents also lists Raspberry Pis and Linux machines, and shows each
  agent's version.
- Signing in is now a page of its own instead of the browser's box. The username
  and password in `.env` still work and are always an admin.
- Settings is a page with a list down the side, and only admins can open it.
- Calmer status colours, the same on the dashboard and the wall screen. Each
  still comes with an icon and a word.
- How long events are kept is now chosen in Settings, History.
  `event_retention_days` in `config.yaml` is no longer used.
- Raspberry Pis are now sorted into **Servers** instead of **Computers**, so one
  that stops answering flashes red. A type you chose yourself is kept.

### Fixed

- Some Windows PCs could be added but never reported: one Windows command trips
  over their network adapters, and that lost the whole report. Each reading now
  stands on its own.
- Home Assistant OS and Supervised, since version 2025.11, keep their log
  somewhere else. Box Beacon finds it there, and says plainly when the token
  isn't an administrator's.
- A web-page check of something that never stops sending, such as a camera's live
  picture, held up every other check.
- One odd reading or name from an agent could stop the whole dashboard opening.
- An empty section in `config.yaml` stopped Box Beacon starting. A mistake in the
  file now says where it is.
- A file cut short by a power cut no longer stops Box Beacon starting: what was
  in it is kept aside, and the log says so.
- With more than about 15 devices down at once, bubbles ran off the circle.
- On Raspberry Pis and Linux machines set up with the installer, the same disk
  could be listed three times.
- An update that couldn't be downloaded left Settings at "Step 1 of 4" for ever.
  It now says what went wrong and tries again. Old versions are also cleared away
  afterwards, so they don't fill an SD card.
- A NAS or Home Assistant that stopped answering wasn't listed under Recent
  changes. It is now.
- The settings backup said everything was sorted automatically even when you had
  chosen types yourself.

### Security

- What each person may do is checked on the server for every request.
- Changes are refused if they come from another website, even in a browser that
  is signed in to Box Beacon.
- Each wrong password makes the next try wait longer.
- No other website can show the dashboard inside its own pages.
- Files holding passwords, keys or tokens are private from the moment they're
  made, and an address with a password in it is refused.
- Anything too big is refused as soon as it is, rather than once it has all
  arrived.

## [1.3.1] - 2026-12-20

### Changed

- An area's **All** tab no longer leaves empty space at the end of each type:
  the next type's cards carry on in the same rows, still in tab order. Each
  card already names its type, and the tabs above give the count of each.

## [1.3.0] - 2026-12-20

### Added

- Short names in the bubbles: every bubble on the Overview and the wall
  screen shows a short name of up to 5 characters, such as MO PC for "Main
  office PC". Box Beacon makes one from each device's name; choose your own
  in Settings → Device types. Short names are in the settings backup.

### Fixed

- Settings → Device types: saving a device that was listed twice (under Needs
  a type and in a search) now always saves the row you pressed.

## [1.2.0] - 2026-12-20

### Added

- Show the wall screen inside Home Assistant or another page: name the pages
  allowed to show it in Settings → Wall screen (Home Assistant can be added
  with one press). Until a page is named, no other page can show it.
- The wall screen over HTTPS on port 8445 (`BOXBEACON_WALL_HTTPS_PORT`), for
  pages opened at an https:// address. It uses Box Beacon's local certificate,
  so it opens while the local HTTPS address is switched on.

## [1.1.2] - 2026-12-20

### Fixed
- Adding a Windows PC then stopped at "Windows could not store the certificate
  Box Beacon signed". Windows refuses to store a certificate from an authority
  it doesn't trust, and Box Beacon's is deliberately not trusted by the PC (the
  agent checks it by fingerprint instead). The agent now stores it the way
  Windows allows for this, joined to the PC's own key, without changing what
  the PC trusts. Leftovers from failed attempts are tidied away.
- The agent's last install message now points to Hardware → Computers.

## [1.1.1] - 2026-12-20

### Fixed
- Adding a Windows PC with the secure agent failed with "The PC sent a
  certificate request Box Beacon can't read" on Windows PowerShell 5.1, which
  every Windows 10 and 11 PC has. The agent now sends its request as plain
  text, and Box Beacon also accepts the way older agents sent it, so their
  yearly certificate renewals keep working.

## [1.1.0] - 2026-12-19

### Added
- Sign in with Microsoft (Entra ID) on site: staff sign in to the local HTTPS
  address with their Microsoft work account. Set it up in Settings → Sign-in
  on site, which shows the redirect URIs to copy into Entra and the steps.
  Optionally limit it to listed emails or domains. A sign-in lasts 12 hours;
  Sign out is next to your name.
- A local HTTPS address (port 8444, `BOXBEACON_HTTPS_PORT`) with Box Beacon's
  own certificate for the addresses you type, renewed by itself. Download the
  certificate from Settings to make PCs and phones trust it.

### Security
- Microsoft sign-in checks Microsoft's signature, the app, your organisation,
  the expiry, a one-time nonce and PKCE, and only returns to pages on this Box
  Beacon. Sessions use a secure, HTTP-only cookie, and changes sent from other
  sites are refused. The client secret is never shown again or put in the
  settings backup. The Box Beacon password keeps working as a way in.

## [1.0.0] - 2026-12-17

### Added
- A wall screen for a TV or spare screen on site: the bubble circle, what
  needs attention (names, types and how long) and the last 24 hours, with a
  clock, big enough to read across a room and fitting the screen without
  scrolling. Switch it on in Settings → Wall screen, which shows its address
  and the screens that opened it in the last day.

### Changed
- Wording throughout is now for offices and the small MSPs who look after
  them: "local network" and "on site" instead of words about houses, and the
  "Smart home" type is now **Automation** (with a building picture). Choices
  and rules saved for the old type move across by themselves.
- The dashboard, Settings and the wall screen say "Produced by Demi War Gods
  Software".

### Security
- The wall screen needs no login, so it is kept apart from the dashboard: off
  until switched on, its own port (8082, `BOXBEACON_WALL_PORT`), local network
  only, refusing anything through Cloudflare, a secret address that can be
  replaced to cut off every screen, and names and colours only.

## [0.7.0] - 2026-12-16

### Added
- Secure Windows agents, set up in Settings → Windows agents. Each PC gets
  its own certificate and reports its hardware over an encrypted connection
  to its own port (8443, or `BOXBEACON_AGENT_PORT`). Box Beacon only accepts
  PCs you have added, and each PC only talks to your Box Beacon.
- A recovery code, shown once at set-up, with Copy, Download and Print. Typing
  it into a rebuilt Box Beacon brings every PC back by itself. Settings can
  also check that a saved copy is right.
- Adding a PC gives a one-line install that works once, within an hour. The
  installer checks Box Beacon's fingerprint and stops if it doesn't match.
- The PC list shows each PC's status, its encrypted connection, when its
  certificate runs out (each PC renews its own) and its last report, with
  Rename, Remove and New code. Remove stops a PC reporting straight away.
- Windows PC cards show CPU load and temperature, memory, graphics card load,
  disk space, each drive's health, wear and temperature, battery health and
  charge cycles, network adapters, and a waiting restart. New limits for
  these in `config.yaml`: `cpu_temp_c`, `gpu_temp_c`, `drive_temp_c`,
  `disk_wear_percent`, `network_errors` and `battery_health_percent`.
- A new Overview: a list of what needs attention (down first, then the
  longest-waiting), a circle with a bubble for every device, and a 24-hour
  bar for each area showing the worst thing in each half hour and the share
  of time it was OK.
- Bubbles grow the longer a problem lasts: amber for the first hour, then red
  growing to three times the size, then purple after 8 hours. A device that
  is down flashes red at twice the size in the middle of the circle, and goes
  back to its place when it comes back. Change the hours with `timing:` in
  `config.yaml`.
- Device types: every device is sorted into a type (switches, storage,
  cameras, recorders, UPS, printers, websites, automation and more) using
  where it came from and a list of common makers and models. Settings →
  Device types shows the ones Box Beacon wasn't sure about with its best
  guess, lets you choose the type of any device, and lets you add your own
  rules such as "Name contains cam → Cameras". Device types are in the
  settings backup.
- Search across every device by name, type, address or problem.

### Changed
- A lighter look. The tabs are now two rows: Overview and five areas
  (Network, Hardware, Internet, Software, Other) along the top, and the types
  in the open area in a smaller row below. On a phone the top tabs show their
  pictures only.
- The dashboard now fits a 1366 × 768 laptop screen without scrolling.
- The problems button at the top now says how many are down, and opens the
  Overview showing only the worst kind.

## [0.6.0] - 2026-12-14

### Added
- Home Assistant in Settings now has "What counts as a problem": amber and
  red limits for unavailable entities and for errors in its log, whether
  pending updates show as a warning, and a list of entities to ignore
  (patterns such as `sensor.*_battery`).
- The Home Assistant tile says which types of entity are unavailable,
  biggest first, for example "420 unavailable: 180 sensor, 120 switch,
  60 light".
- Settings warns when a NAS added there has the same name as one in
  config.yaml, which means the config.yaml one (and its login) is used.
- The top right shows who is signed in: the email address when signed in
  through Cloudflare (marked ☁), or the Box Beacon username.

### Changed
- Clearer Home Assistant token instructions: the token is at the bottom of
  your profile page on most versions, or on the Security tab on some. The
  instructions link straight to your Home Assistant's profile page, and say
  the port can be left out.
- When one connection can't be reached (a Home Assistant, a NAS), it shows
  as one red card saying why, instead of a grey card and a red card.
- Devices are listed by name everywhere, with numbers counted properly
  (NAS1, NAS2 … NAS10), instead of problems first. A device's volumes and
  disks are listed in name order too; its checks still show problems first.

## [0.5.0] - 2026-12-13

### Added
- UniFi and Home Assistant in Settings: enter the address and an API key
  (or a local username and password) for UniFi, and the address and a
  long-lived access token for Home Assistant, then Save. Watching starts
  straight away. Keys, passwords and tokens are never sent back to the
  browser. A connection already in config.yaml is shown, with Manage it
  here instead to copy it across; a Settings connection replaces the
  config.yaml one, so nothing is watched twice.
- Save and Clear under every part of Settings. Clear forgets what was saved
  there, password, key or token included, so you can start over.
- Download settings backup: a Markdown file of every setting (addresses,
  ports, usernames, choices). Passwords, API keys and tokens are never in it.

### Changed
- Settings is laid out in two columns, each part on its own colour:
  UniFi, Home Assistant and QNAP use the colours of their tabs.

## [0.4.1] - 2026-12-13

### Fixed
- The updater now waits for Box Beacon to come back before reporting, and
  keeps trying for up to 2 minutes. Before, a report sent while Box Beacon
  was restarting was lost: Settings kept showing "Installing" and a pressed
  Update now was retried every 5 minutes.
- The updater refuses a release whose version inside does not match its
  name, before building anything, and says why. Such a release used to be
  installed, judged a failure and removed again.
- The updater's log lines now appear as they happen, each with its own time.

## [0.4.0] - 2026-12-13

### Added
- QNAP storage in Settings: enter one QNAP username and password and the IP
  address of each NAS, with + Add another NAS for more, then Save. Box
  Beacon starts watching them straight away, without a restart. Mistakes
  (a mistyped address, a missing password) are explained and nothing is
  saved until they are fixed. The password is never sent back to the
  browser.
- Update progress in Settings: while a new version installs, a progress bar
  shows the step (Downloading, Building, Restarting, Checking), how long it
  has been running and how long building usually takes on this machine.
  The window keeps going while Box Beacon restarts, and the dashboard
  reloads itself on the new version when the update finishes.

### Fixed
- A QNAP that gives no usable answer now says to check the address and
  port, instead of showing a confusing internal error.

## [0.3.0] - 2026-12-13

### Added
- Single sign-on through Cloudflare Access: set `CF_ACCESS_TEAM_DOMAIN` and
  `CF_ACCESS_AUD` in `.env` and anyone Cloudflare Access lets in needs no
  Box Beacon password. Every visit's Cloudflare pass is checked (signature,
  application, team and expiry), so it cannot be faked. The local address
  still asks for the password, or can be turned off by leaving
  `UI_PASSWORD` empty. See README > Single sign-on.

## [0.2.0] - 2026-12-13

### Added
- Press a total on the Overview (Critical, Warning, OK or Unknown) to show
  only those devices and recent changes; press it again or Show all to
  clear it.
- The issues badge at the top right opens the Overview showing only the
  critical devices (or the warnings, if nothing is critical).
- Settings window, opened with the cog in the top right corner. Shows the
  running version and controls updates: install automatically (on by
  default), Check now and Update now.
- Automatic updates: run `sudo python3 updater/boxbeacon_update.py install`
  once and Box Beacon checks hourly for a newly published version, installs
  it, makes sure it starts, and goes back to the previous version if it does
  not. Hand-edited files are never overwritten: the update waits and
  Settings says which files are in the way.
- `BOXBEACON_PORT` in `.env` sets the dashboard's port, for machines where
  another app already uses 8080. No need to edit `docker-compose.yml`.
- Box Beacon logo: a lighthouse on a six-port network switch. Shown in the
  dashboard header and the browser tab; SVG and PNG files in `assets/`.

### Changed
- The example settings now name the dashboard "Box Beacon".
- New dashboard look: each device type has a folder-shaped tab in its own
  dark colour, and the open tab joins a panel of the same colour. The tab row
  lines up exactly with the panel, and scrolls sideways on phones. The page
  around it fades from charcoal to dark purple. The dashboard is now always
  dark.
- Tab badges now show how many devices have problems (for example ✕ 2)
  instead of the total, which they still show when everything is fine.
- The detail window takes the colour of the device's type, and closes when
  you move to another tab.
- Left and right arrow keys move between tabs.
- New README: what Box Beacon watches, what you need, a step-by-step install,
  how to connect each kind of device, remote access, settings and updating.
- Renamed the project from LabPulse to Box Beacon. Settings are now
  `BOXBEACON_*`, agent files are `boxbeacon_agent.py` and
  `boxbeacon-agent.ps1`, and the Windows agent installs to
  `C:\ProgramData\BoxBeacon`.
- Licence is now the PolyForm Strict License 1.0.0: free to use for
  noncommercial purposes; no copying, sharing, changing or commercial use
  without a separate licence (was MIT). Copyright: Demi War Gods Software.
- Docker images are now published only for tagged releases.

### Fixed
- The Close button in a device's detail window now closes it. Clicking
  anywhere inside the window used to reopen it straight away.

### Security
- Login is now compulsory. Until `UI_USERNAME` and a `UI_PASSWORD` of at
  least 12 characters are set, the dashboard shows a setup page instead of
  opening. Only agent reports, the health check and the logo work without
  logging in.

## [0.1.0] - 2026-12-11

First working build. Not published.

### Added
- Web dashboard with an Overview heat map (green, amber, red, grey) and a tab
  per device type: Network, Raspberry Pi, QNAP, Home Assistant, Windows,
  Linux and Services.
- Device detail pop-up with checks, usage bars and device information.
- Recent changes list that records every colour change.
- UniFi collector, using an API key or a local account: gateways, switches,
  access points, firmware updates, client counts, WAN and internet health.
- Home Assistant collector: log errors from the last hour, unavailable
  entities and pending updates.
- QNAP collector: system health, CPU, memory, temperatures, volumes, disk
  SMART status, fans and firmware updates.
- Ping, TCP port and web checks for any other device or service.
- Python agent for Raspberry Pi and Linux: CPU, memory, temperature, disks,
  under-voltage and throttling, reboot required, failed services, and
  unhealthy Docker containers. Runs in Docker or as a systemd service.
- PowerShell agent for Windows: CPU, memory, disks, pending reboot, stopped
  services, event log errors and Microsoft Defender status. Installs as a
  scheduled task.
- Docker and Docker Compose setup for the Raspberry Pi, with an optional
  Cloudflare Tunnel service for remote viewing.
- Optional username and password for the dashboard.
- GitHub Actions workflow that builds the Docker image for arm64 and amd64.
