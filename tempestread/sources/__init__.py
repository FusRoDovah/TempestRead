"""Online sources in the format of the Mangayomi app (JavaScript extensions for manga and novels).

The scripts run in the user interface, each in a sandboxed frame without network access of its own (see
ui/sources/). Everything they fetch goes through fetch.py here, which decides what may be reached.
"""
