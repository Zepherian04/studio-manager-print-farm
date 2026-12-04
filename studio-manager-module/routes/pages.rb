# Pages for signed-in users and for staff, and the two lines the module adds
# to Studio Manager's own pages.
#
# Addresses use hyphens, as the UNL web standards ask.

helpers PrintFarm::RouteHelpers

get '/print-farm/?' do
  pf_require_login('print-farm')
  pf_breadcrumb('Print Farm')
  pf_page :home, :manager => pf_manager?
end

# Where the plugin sends a member whose print was refused for want of a
# reservation: Studio Manager's own reservation page.
get '/print-farm/reserve/?' do
  redirect PrintFarm::Host::RESERVE_PAGE, 303
end

before '/admin/print-farm*' do
  raise Sinatra::NotFound unless pf_manager?
end

get '/admin/print-farm/?' do
  pf_require_login
  pf_breadcrumb('Admin', '/admin/')
  pf_breadcrumb('Print Farm')
  pf_page :admin_home, :version => PrintFarm::VERSION,
                       :backend => PrintFarm::Host.config.fetch('backend', 'fleet_hub')
end

# Studio Manager's member home page gets one line: the member's print farm
# filament against the shop's notice threshold, and a notice when over it.
# Nothing is blocked, and none of it goes to OrcaSlicer. Added to the page
# Studio Manager has already built, so no Studio Manager file is changed. If
# the place it goes is not found (host.rb), the page is left as it is.
after '/home/?' do
  next unless request.get? && response.status == 200 && pf_signed_in_user
  begin
    usage = PrintFarm::FilamentUsage.for_member(PrintFarm::Host.service_space_id, pf_signed_in_user.id)
    line = erb(:usage_line, :views => PrintFarm::VIEWS_DIR, :layout => false, :locals => { :usage => usage })
    body PrintFarm::Host.add_to_home(Array(body).join, line)
  rescue StandardError => error
    # Studio Manager's page is shown without the line, whatever went wrong.
    warn "print farm home page line: #{error.class}"
  end
end

# Studio Manager's admin home page gets a row with a button to the print
# farm's admin pages, for staff with the print farm permission only.
after '/admin/?' do
  next unless request.get? && response.status == 200
  begin
    next unless pf_manager?
    row = erb(:admin_row, :views => PrintFarm::VIEWS_DIR, :layout => false)
    body PrintFarm::Host.add_to_admin(Array(body).join, row)
  rescue StandardError => error
    warn "print farm admin button: #{error.class}"
  end
end
