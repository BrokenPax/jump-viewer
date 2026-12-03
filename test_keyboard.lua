local active, current = nil, ""
local bindings = {}
hl = {
  get_active_window = function() return active end,
  get_current_submap = function() return current end,
  dsp = { submap = function(name) return name end, no_op = function() return "noop" end },
  dispatch = function(name) current = name == "reset" and "" or name end,
  bind = function(key, callback, options) bindings[key] = { callback, options } end,
  define_submap = function(_, callback) callback() end,
  on = function() end,
  timer = function() end,
  window_rule = function() end,
}
dofile("jump-remote-keyboard.lua")
local remote = { address = "remote", class = "steam_app_0", tags = { "jump-remote" } }
local helper = { address = "helper", class = "steam_app_0", tags = {} }
local local_app = { address = "local", class = "terminal", tags = {} }
active = remote
jump_viewer_keyboard.refresh()
assert(current == "jump-remote", "Remote focus must capture shortcuts")
jump_viewer_keyboard.toggle()
assert(current == "", "Escape must restore Linux shortcuts")
jump_viewer_keyboard.refresh()
assert(current == "", "Timer must not undo explicit keyboard release")
jump_viewer_keyboard.toggle()
assert(current == "jump-remote", "Second escape must restore remote mode")
active = local_app
jump_viewer_keyboard.refresh()
assert(current == "", "Focusing a local app must restore normal shortcuts")
active = remote
jump_viewer_keyboard.refresh()
assert(current == "jump-remote", "Returning to the remote must re-enable remote mode")
active = helper
jump_viewer_keyboard.refresh()
assert(current == "", "Helper windows must not capture the keyboard")
current = "another-map"
active = local_app
jump_viewer_keyboard.refresh()
assert(current == "another-map", "Other applications' submaps must be preserved")
assert(bindings.catchall[2].non_consuming, "Unmatched keys must pass through")
print("Keyboard focus, escape, re-entry, helper exclusion, and submap preservation passed")
