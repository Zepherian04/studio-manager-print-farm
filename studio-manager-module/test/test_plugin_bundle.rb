# Tests lib/plugin_bundle.rb against the real plugin and installers in
# ../orca-plugin: the one file a member downloads, and the plugin a plugin
# fetches to update itself.

require_relative 'support'
require 'digest'
require 'tempfile'

class PluginBundleTest < Minitest::Test
  Bundle = PrintFarm::PluginBundle
  ADDRESS = 'https://studio.example.edu'.freeze
  ADDRESS_LINE = %(STUDIO_MANAGER = "#{ADDRESS}").freeze

  def test_the_plugin_is_handed_out_with_this_sites_address_and_its_own_version
    bytes, version, sha256 = Bundle.current(ADDRESS)
    assert_equal 1, bytes.scan(/^STUDIO_MANAGER[ \t]*=.*$/).length
    assert_includes bytes.lines.map(&:chomp), ADDRESS_LINE
    assert_match(/\A\d+\.\d+\.\d+\z/, version)
    assert_includes bytes, %(VERSION = "#{version}")
    assert_equal Digest::SHA256.hexdigest(bytes), sha256
    refute_includes bytes, "\r"
  end

  def test_the_linux_download_is_the_installer_then_the_plugin
    name, _type, bytes = Bundle.build('linux', ADDRESS)
    installer, plugin = bytes.split("#==== print_farm.py ====\n", -1)
    assert_equal 'print-farm-setup.sh', name
    assert installer.start_with?('#!')
    assert_equal Bundle.current(ADDRESS).first, plugin
  end

  def test_the_windows_download_has_both_sections_and_windows_line_endings
    name, _type, bytes = Bundle.build('windows', ADDRESS)
    assert_equal 'print-farm-setup.cmd', name
    lines = bytes.split("\r\n", -1)
    refute_includes lines.join, "\n"
    script = lines.index('::==== install-windows.ps1 ====')
    plugin = lines.index('::==== print_farm.py ====')
    assert script && plugin && script < plugin
    assert_includes lines[plugin..-1], ADDRESS_LINE
    assert bytes.ascii_only?, 'Windows PowerShell reads the script in the computer\'s own code page'
  end

  def test_the_macos_download_is_the_linux_one_in_an_archive
    name, _type, bytes = Bundle.build('macos', ADDRESS)
    file = Tempfile.new(['setup', '.zip'])
    file.binmode
    file.write(bytes)
    file.close
    linux = Bundle.build('linux', ADDRESS).last
    assert_equal 'print-farm-setup.zip', name
    assert_equal linux, PrintFarm::Archive.read(file.path, Bundle::MACOS_ENTRY, linux.bytesize).force_encoding('UTF-8')
  end

  def test_no_address_means_no_plugin
    assert_raises(Bundle::Bad) { Bundle.current(nil) }
  end

  def test_a_plugin_with_two_address_lines_is_never_handed_out
    plugin = %(STUDIO_MANAGER = "a"\nSTUDIO_MANAGER = "b"\n)
    assert_raises(Bundle::Bad) { Bundle.addressed(plugin, ADDRESS) }
  end
end
