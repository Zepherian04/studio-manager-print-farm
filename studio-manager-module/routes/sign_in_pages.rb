# The browser side of signing in from OrcaSlicer, and the page where a member
# sees and disconnects the OrcaSlicer installs signed in to their account.
#
# OrcaSlicer opens /print-farm/sign-in/ in the system browser. The member signs
# in with the site's own sign-in, and the browser is sent straight back to the
# plugin's listener on their own computer with a one-time code. Nothing is
# typed, and nothing that names the member goes back with it.
#
# Everything that names a person stays on these pages, in the browser.

module PrintFarm
  SIGN_IN_PAGE = '/print-farm/sign-in/'.freeze
  DEVICES_PAGE = '/print-farm/devices/'.freeze
end

get '/print-farm/sign-in/?' do
  # The request is kept in the session across the site's sign-in, because a
  # shop with local sign-in comes back to this address without its query.
  if params.key?('redirect_uri')
    request_hash, problem = PrintFarm::SignIn.request_from(params)
    if request_hash.nil?
      session.delete(:print_farm_sign_in)
      pf_breadcrumb('Print Farm', '/print-farm/')
      pf_breadcrumb('Sign In from OrcaSlicer')
      halt 400, pf_page(:sign_in_problem, :problem => problem)
    end
    session[:print_farm_sign_in] = request_hash
  end

  pf_require_login('print-farm/sign-in')

  request_hash = session.delete(:print_farm_sign_in)
  if request_hash.nil?
    pf_breadcrumb('Print Farm', '/print-farm/')
    pf_breadcrumb('Sign In from OrcaSlicer')
    halt 400, pf_page(:sign_in_problem, :problem => 'Start signing in from OrcaSlicer.')
  end

  code = PrintFarm::SignIn.issue_code(PrintFarm::Host.service_space_id, pf_signed_in_user.id, request_hash)
  if code.nil?
    pf_breadcrumb('Print Farm', '/print-farm/')
    pf_breadcrumb('Sign In from OrcaSlicer')
    halt 503, pf_page(:sign_in_problem, :problem => 'Too many sign-ins are in progress. Try again in a few minutes.')
  end

  # Not a redirect helper that adds the site's address: the target is the
  # member's own computer.
  headers 'Cache-Control' => 'no-store', 'Referrer-Policy' => 'no-referrer'
  redirect PrintFarm::SignIn.return_address(request_hash, code), 303
end

get '/print-farm/devices/?' do
  pf_require_login('print-farm/devices')
  pf_breadcrumb('Print Farm', '/print-farm/')
  pf_breadcrumb('Connected Devices')

  tokens = PrintFarm::Token.live
                           .where(:service_space_id => PrintFarm::Host.service_space_id,
                                  :user_id => pf_signed_in_user.id)
                           .order(:created_at => :desc).to_a
  pf_page :devices, :tokens => tokens, :form_token => pf_form_token
end

post '/print-farm/devices/:id/disconnect/?' do
  pf_require_login('print-farm/devices')
  pf_check_form_token!
  token = PrintFarm::Token.find_by(:id => params[:id],
                                   :service_space_id => PrintFarm::Host.service_space_id,
                                   :user_id => pf_signed_in_user.id)
  raise Sinatra::NotFound if token.nil?

  PrintFarm::SignIn.revoke(token)
  pf_flash(:success, 'OrcaSlicer Disconnected', 'That OrcaSlicer can no longer send prints. To use it again, sign in from it again.')
  redirect PrintFarm::DEVICES_PAGE
end
