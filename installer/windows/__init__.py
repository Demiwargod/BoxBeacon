"""
Box Beacon on Windows, as one file to download: BoxBeacon-Setup.exe.

    setup_window.py  the installer itself: its window, and its quiet way for updates
    steps.py         what installing, updating and removing do, in order
    windows.py       the things only Windows has: services, the firewall, tasks and so on
    places.py        where everything goes
    program.py       BoxBeacon.exe: Box Beacon running as a service, and its updates
    build.py         makes BoxBeacon-Setup.exe out of all this, on a Windows computer

What uses it: .github/workflows/windows-installer.yml builds it for every release.
What it needs: requirements-windows.txt to build it. The finished file needs nothing at all.
"""
