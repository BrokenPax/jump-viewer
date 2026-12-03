-- Remote keyboard mode for the windows tagged by the local Jump Viewer.
-- Loaded after Omarchy's normal bindings. No normal binding is removed.
local map = "jump-remote"
local paused_address = nil
local last_address = nil

local function is_remote(window)
  if not window or window.class ~= "steam_app_0" then return false end
  local tags = window.tags
  if type(tags) == "table" then
    for _, tag in pairs(tags) do
      if tag == "jump-remote" then return true end
    end
  elseif type(tags) == "string" then
    for tag in tags:gmatch("[^,%s]+") do
      if tag == "jump-remote" then return true end
    end
  end
  return false
end

local function current_map()
  return hl.get_current_submap() or ""
end

local function release()
  local window = hl.get_active_window()
  paused_address = window and window.address or nil
  if current_map() == map then hl.dispatch(hl.dsp.submap("reset")) end
end

local function toggle()
  local window = hl.get_active_window()
  if not is_remote(window) then return end
  if current_map() == map then
    release()
  else
    paused_address = nil
    last_address = window.address
    hl.dispatch(hl.dsp.submap(map))
  end
end

local function refresh()
  local window = hl.get_active_window()
  if is_remote(window) then
    if last_address ~= window.address then paused_address = nil end
    last_address = window.address
    local current = current_map()
    if paused_address ~= window.address and (current == "" or current == "reset") then
      hl.dispatch(hl.dsp.submap(map))
    end
  else
    last_address = nil
    paused_address = nil
    if current_map() == map then hl.dispatch(hl.dsp.submap("reset")) end
  end
end

local options = { description = "Toggle Jump remote keyboard / Linux shortcuts", allow_input_capture = true }
hl.bind("CTRL + ALT + Escape", toggle, options)
hl.define_submap(map, function()
  hl.bind("CTRL + ALT + Escape", toggle, options)
  hl.bind("catchall", hl.dsp.no_op(), { non_consuming = true })
end)

hl.on("window.active", refresh)
hl.on("window.close", refresh)
hl.on("window.title", refresh)
hl.on("workspace.active", refresh)
-- Covers a tag applied to a window which already has focus.
hl.timer(refresh, { timeout = 250, type = "repeat" })
refresh()

-- Inspectable recovery hook; the GUI-independent escape binding is primary.
jump_viewer_keyboard = { refresh = refresh, release = release, toggle = toggle, is_remote = is_remote }

-- Wine advertises indirect input focus. Direct input for these tagged remote
-- windows keeps keyboard focus reliable when returning from another workspace.
-- Computer-list/helper windows and other Proton apps are outside this rule.
hl.window_rule({
  name = "jump-viewer-keyboard-focus",
  match = { class = "^steam_app_0$", tag = "jump-remote" },
  allows_input = true,
})
