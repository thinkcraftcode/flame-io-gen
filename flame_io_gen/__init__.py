"""flame-io-gen — route Flame clips out to generative video services and back.

The Flame hook entry point is flame_io_gen_hook.py, one level up, NOT this
package. Nothing is imported here on purpose: Flame scans the hook folder and
imports .py files it finds, and anything heavy or failing at package-import
time takes the whole hook down with it.
"""
