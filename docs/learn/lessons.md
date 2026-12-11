# Python lessons

One lesson per change, each built on real Box Beacon code. Every lesson has
three parts: the idea, where it lives in the code, and a short exercise. Do the
exercise before moving on; it takes about 10 minutes.

---

## Lesson 1 – Dataclasses: describing a thing in a few lines

**The idea.** Programs pass around "things" with several pieces of
information: a device has a name, a category, a list of checks. A `dataclass`
is the shortest way to describe such a thing in Python. You list the fields
and their types, and Python writes the boring code (creating it, printing it,
comparing two of them) for you.

**Where it is.** `app/models.py`, the `Check` class:

```python
@dataclass
class Check:
    name: str
    status: Status
    detail: str = ""
```

- `@dataclass` is a *decorator*: it changes the class below it.
- `name: str` means "a field called name, holding text".
- `detail: str = ""` gives a default, so you can leave it out.

The `Device` class in the same file has a `status` *property*: it looks like a
field, but it is worked out each time you ask, by taking the worst check.

**Try it yourself.** In a terminal, from the project folder:

```bash
python3
>>> from app.models import Check, Device, Status
>>> cpu = Check("CPU", Status.OK, "12%")
>>> disk = Check("Disk /", Status.WARN, "84%")
>>> pi = Device(id="test", name="My Pi", category="pi", source="me", checks=[cpu, disk])
>>> pi.status
>>> pi.summary
```

Then add a third check with `Status.CRIT` to `pi.checks` and ask for
`pi.status` again. Why did it change?

---

## Lesson 2 – Tests: proving the code works, every time

**The idea.** A test is a small function that uses your code and checks the
answer with `assert`. If the answer is wrong, the test fails and tells you
which values were involved. Tests are rule 2's Test 1: they run in under a
second, so you can run them after every change and know straight away if
something broke.

**Where it is.** `tests/test_thresholds.py`:

```python
def test_level_at_warning_is_amber():
    # "at or above" the first number turns amber, so exactly 80 counts.
    assert level(80, [80, 90]) == Status.WARN
```

- The name starts with `test_`, so `pytest` finds it automatically.
- `assert something` means "this must be true".
- Good test names read like a sentence about the behaviour.

`tests/conftest.py` holds shared set-up that pytest loads before every test,
such as the fake browser called `client` used in `tests/test_api.py`.

**Try it yourself.**

```bash
pip install -r requirements-dev.txt
pytest -v
```

1. Every test should pass. Now open `app/thresholds.py` and change
   `if value >= warn:` to `if value > warn:`. Run `pytest` again: which test
   fails, and why? Change it back.
2. Write a new test in `tests/test_thresholds.py` that checks
   `level(89.9, [80, 90])` is amber. Run `pytest` to see it pass.
