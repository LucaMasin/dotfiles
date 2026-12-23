local lazypath = vim.fn.stdpath("data") .. "/lazy/lazy.nvim"
local lazy_init = lazypath .. "/lua/lazy/init.lua"
local lazy_ready = true

if vim.uv.fs_stat(lazy_init) == nil then
	if vim.uv.fs_stat(lazypath) ~= nil then
		local base = lazypath .. ".broken-" .. os.date("%Y%m%d%H%M%S")
		local backup = base
		local suffix = 1
		while vim.uv.fs_stat(backup) do
			backup = base .. "-" .. suffix
			suffix = suffix + 1
		end
		local moved, err = vim.uv.fs_rename(lazypath, backup)
		if not moved then
			vim.notify(
				"lazy.nvim: failed to move incomplete install aside: " .. tostring(err),
				vim.log.levels.ERROR
			)
			lazy_ready = false
		end
	end
	if lazy_ready then
		local output = vim.fn.system({
			"git",
			"clone",
			"--filter=blob:none",
			"https://github.com/folke/lazy.nvim.git",
			"--branch=stable", -- latest stable release
			lazypath,
		})
		if vim.v.shell_error ~= 0 or vim.uv.fs_stat(lazy_init) == nil then
			vim.notify(
				"lazy.nvim: failed to clone: " .. vim.trim(output),
				vim.log.levels.ERROR
			)
			lazy_ready = false
		end
	end
end

if lazy_ready then
	vim.opt.rtp:prepend(lazypath)
end

require("vim-options")
require("config.remote_clipboard").setup()
if lazy_ready then
	require("lazy").setup("plugins")
end

--require("nordic.nvim").setup()
