# The "Set Up OrcaSlicer" page, and the downloads it links to: the OrcaSlicer
# plugin with its installer, as one file for each operating system, with this
# site's address written in (lib/plugin_bundle.rb).
#
# A member comes here before OrcaSlicer can talk to Studio Manager at all, so
# these are ordinary pages behind the site's own sign-in. Nothing about the
# member goes into a download.

module PrintFarm
  SET_UP_PAGE = '/print-farm/set-up-orcaslicer/'.freeze
  # OrcaSlicer's own download page: its newest release, whichever that is. No
  # version is named here or on the page.
  ORCASLICER_DOWNLOADS = 'https://github.com/OrcaSlicer/OrcaSlicer/releases/latest'.freeze
end

get '/print-farm/set-up-orcaslicer/?' do
  pf_require_login('print-farm/set-up-orcaslicer')
  pf_breadcrumb('Print Farm', '/print-farm/')
  pf_breadcrumb('Set Up OrcaSlicer')
  pf_page :set_up, :available => !pf_api_plugin.nil?, :orcaslicer => PrintFarm::ORCASLICER_DOWNLOADS,
                   :linux_file => PrintFarm::PluginBundle::SYSTEMS['linux'][:file_name]
end

get '/print-farm/set-up-orcaslicer/:system/?' do
  pf_require_login('print-farm/set-up-orcaslicer')
  # pf_api_plugin is nil, and logs why, when no plugin can be built for this site.
  raise Sinatra::NotFound unless PrintFarm::PluginBundle::SYSTEMS.key?(params[:system]) && pf_api_plugin
  file_name, content_type, bytes = PrintFarm::PluginBundle.build(params[:system], PrintFarm::Host.site_address)
  headers 'Content-Type' => content_type, 'Content-Disposition' => "attachment; filename=\"#{file_name}\"",
          'Cache-Control' => 'no-store'
  bytes
end
