"""
Readers: one for each make of smart thing, to find out what it's called and whether it's on.

What it does:
    A smart plug is easy to find on a network, but most of them won't say their
    name or whether they're on to just anybody. Each file in this folder knows
    how to ask one make:

      homeassistant.py   everything Home Assistant knows, if there is one
      shelly.py          Shelly: they tell anyone who asks
      meross.py          Meross: they want a key, which is in the owner's Meross account
      hue.py             Philips Hue: the bridge wants its button pressed, once
      tplink.py          Kasa and Tapo: the newer ones want the owner's TP-Link sign-in

    They only ever ask. Nothing in this folder can switch anything on or off.

What uses it: app/smart_things.py, which asks each of them every half a minute.
What it needs: httpx, and websockets for Home Assistant.
"""

from __future__ import annotations

from .base import Nearby, Reader, SmartThing
from .homeassistant import HomeAssistantReader
from .hue import HueReader
from .meross import MerossReader
from .shelly import ShellyReader
from .tplink import TPLinkReader

# In the order they're shown. Home Assistant goes first: whatever it knows doesn't have to be asked again.
READERS = (HomeAssistantReader, ShellyReader, MerossReader, HueReader, TPLinkReader)

__all__ = ["READERS", "HomeAssistantReader", "HueReader", "MerossReader", "Nearby", "Reader", "ShellyReader", "SmartThing", "TPLinkReader"]
