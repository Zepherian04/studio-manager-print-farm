# The OrcaSlicer plugin and its installer, joined into one file a member
# downloads from the "Set Up OrcaSlicer" page (routes/set_up_pages.rb) and
# runs, with this site's address written into the plugin. The same plugin,
# on its own, is what the plugin API gives a plugin that updates itself
# (routes/api.rb, GET plugin).
#
# The plugin and the installers are the files in the orca-plugin folder that
# sits beside this module in the same repository. They are read each time
# they are needed, so a new plugin is handed out as soon as the repository on
# the server is updated. If the folder or a file is missing, there is no
# download and no version, and nothing else in the module changes.
#
# A bundle is the installer followed by named sections. A section starts with
# a marker line on its own and runs to the next marker or the end of the file:
#
#   Windows  print-farm-setup.cmd, CRLF line endings:
#              install-windows.cmd
#              ::==== install-windows.ps1 ====    then install-windows.ps1
#              ::==== print_farm.py ====          then the plugin
#   Linux    print-farm-setup.sh, LF line endings:
#              install-unix.sh
#              #==== print_farm.py ====           then the plugin
#   macOS    print-farm-setup.zip: a ZIP holding print-farm-setup.command, the
#            Linux bundle's bytes, marked executable. A file downloaded bare
#            loses that mark, which is the only reason for the ZIP.
#
# The installers read this format themselves (orca-plugin/install/). Nothing
# here understands them: this file joins the parts, replaces one line, and
# wraps one of the results in a ZIP. Nothing about the member goes into a
# bundle, so every member is handed the same bytes.

require 'digest'

module PrintFarm
  module PluginBundle
    # The bundle cannot be built from the files as they are.
    class Bad < StandardError; end

    FOLDER = File.expand_path('../orca-plugin', ROOT_DIR).freeze
    PLUGIN = 'print_farm.py'.freeze

    # For each system: the download's file name and content type, the parts in
    # order, and how a marker line is written.
    SYSTEMS = {
      'windows' => { :file_name => 'print-farm-setup.cmd', :content_type => 'application/octet-stream',
                     :parts => ['install/install-windows.cmd', 'install/install-windows.ps1', PLUGIN], :marker => '::==== %s ====' },
      'linux' => { :file_name => 'print-farm-setup.sh', :content_type => 'application/x-sh',
                   :parts => ['install/install-unix.sh', PLUGIN], :marker => '#==== %s ====' },
      'macos' => { :file_name => 'print-farm-setup.zip', :content_type => 'application/zip' }
    }.freeze
    MACOS_ENTRY = 'print-farm-setup.command'.freeze
    EXECUTABLE = 0o755

    # The line of the plugin that names the Studio Manager it talks to, and
    # the header line that gives its version. The installers read both lines
    # the same way (install-windows.ps1, install-unix.sh).
    ADDRESS_LINE = /^STUDIO_MANAGER[ \t]*=.*$/.freeze
    VERSION_LINE = /^#[ \t]*version[ \t]*=[ \t]*"(\d+(?:\.\d+)*)"/.freeze

    def self.available?
      SYSTEMS.values.flat_map { |system| system[:parts].to_a }.uniq.all? { |part| File.file?(File.join(FOLDER, part)) }
    end

    # The plugin as this site hands it out, with what the plugin API says
    # about it: [bytes, version, SHA-256 of those bytes in hex]. nil if this
    # server has no plugin to hand out. The three come from one reading of the
    # file, so they cannot disagree, and nothing is kept between requests.
    def self.current(address)
      return nil unless available?
      bytes = addressed(part(PLUGIN), address)
      [bytes, bytes[VERSION_LINE, 1], Digest::SHA256.hexdigest(bytes)]
    end

    # The download for one system as [file name, content type, bytes], with
    # this site's address (Host.site_address) in the plugin.
    def self.build(system, address)
      details = SYSTEMS.fetch(system)
      bytes = system == 'macos' ? Archive.store(MACOS_ENTRY, joined('linux', address), EXECUTABLE) : joined(system, address)
      [details[:file_name], details[:content_type], bytes]
    end

    # The installer and its sections as one text, in the system's line endings.
    def self.joined(system, address)
      details = SYSTEMS.fetch(system)
      texts = details[:parts].map { |name| name == PLUGIN ? addressed(part(name), address) : part(name) }
      names = details[:parts].drop(1).map { |name| format(details[:marker], File.basename(name)) + "\n" }
      text = texts.first + names.zip(texts.drop(1)).flatten.join
      system == 'windows' ? text.gsub("\n", "\r\n") : text
    end

    # One file of the plugin folder with LF line endings, ending in a newline,
    # so that a marker never lands in the middle of a line. On a Windows
    # checkout some of these files have CRLF endings.
    def self.part(name)
      text = File.binread(File.join(FOLDER, name)).gsub(/\r\n?/, "\n")
      text.end_with?("\n") ? text : text + "\n"
    end

    # The plugin with this site's address in place of the one in git, which is
    # a developer's own computer. Exactly one line must name the address: with none, or
    # two, a plugin pointing somewhere else could be handed out.
    def self.addressed(plugin, address)
      raise Bad, 'this site has no usable address in its config (app, URL)' if address.nil?
      found = plugin.scan(ADDRESS_LINE).length
      raise Bad, "the plugin file has #{found} STUDIO_MANAGER lines, not one" unless found == 1
      plugin.sub(ADDRESS_LINE) { "STUDIO_MANAGER = \"#{address}\"" }
    end
  end
end
