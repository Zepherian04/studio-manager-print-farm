# The plugin API, used by the OrcaSlicer plugin. JSON only, bearer token only.
#
# Nothing here reads the session cookie, and no answer carries personal data:
# OrcaSlicer is told that it is signed in, never as whom. No answer is ever
# 401, because Studio Manager's sign-in layer turns a 401 into a redirect.
# Every answer is built from named fields (lib/status_view.rb, lib/print_jobs.rb).

module PrintFarm
  API_PREFIX = '/api/print-farm/v1'.freeze

  module ApiHelpers
    # What the plugin sent: a small JSON object, or ordinary form fields.
    def pf_api_input
      return params unless request.media_type == 'application/json'
      parsed = begin
        JSON.parse(request.body.read(4096).to_s)
      rescue JSON::ParserError
        nil
      end
      parsed.is_a?(Hash) ? parsed : {}
    end

    # The token this request carries, or a 403 that says to sign in.
    def pf_api_token!
      token = PrintFarm::SignIn.authenticate(PrintFarm::Host.service_space_id,
                                             request.env['HTTP_AUTHORIZATION'])
      pf_json 403, 'error' => 'not_authenticated', 'message' => 'Sign in to continue.' if token.nil?
      token
    end

    # Runs an API route, and answers JSON if it fails, never the site's own
    # error page. The log gets the error's class and where it happened, not
    # its message, which could hold data. (A halt is a throw, not an error, so
    # pf_json passes straight through.)
    def pf_api_guard
      yield
    rescue StandardError => error
      warn "print farm API: #{error.class}\n  #{Array(error.backtrace).first(15).join("\n  ")}"
      pf_json 500, 'error' => 'server_error', 'message' => 'Something went wrong. Try again in a moment.'
    end

    # The plugin this site hands out, as [bytes, version, SHA-256], or nil if
    # it has none it can hand out. Why not is logged: the reason names files
    # and config keys only.
    def pf_api_plugin
      bytes, version, sha256 = PrintFarm::PluginBundle.current(PrintFarm::Host.site_address)
      version.nil? ? nil : [bytes, version, sha256]
    rescue PrintFarm::PluginBundle::Bad => error
      warn "print farm plugin: #{error.message}"
      nil
    end

    # A printer OrcaSlicer may see, by the id it was given, or nil.
    def pf_api_printer(public_id)
      PrintFarm::Printer.in_space(PrintFarm::Host.service_space_id).find_by(:public_id => public_id.to_s, :on_hub => true)
    end
  end
end

helpers PrintFarm::ApiHelpers

# The plugin trades the one-time code its listener received for a token. The
# answer is two fields and nothing else.
post "#{PrintFarm::API_PREFIX}/token" do
  pf_api_guard do
    input = pf_api_input
    traded = PrintFarm::SignIn.trade(PrintFarm::Host.service_space_id,
                                     input['code'], input['code_verifier'], input['redirect_uri'])
    if traded.nil?
      pf_json 400, 'error' => 'invalid_grant', 'message' => 'That sign-in did not finish. Sign in again.'
    end
    secret, seconds = traded
    pf_json 200, 'access_token' => secret, 'expires_in' => seconds
  end
end

get "#{PrintFarm::API_PREFIX}/session" do
  pf_api_guard do
    token = pf_api_token!
    pf_json 200, 'authenticated' => true, 'expires_in' => token.seconds_left
  end
end

# Signing out.
delete "#{PrintFarm::API_PREFIX}/session" do
  pf_api_guard do
    PrintFarm::SignIn.revoke(pf_api_token!)
    pf_json 200, 'authenticated' => false
  end
end

# The printers OrcaSlicer may show this member, those whose tool they may
# reserve, or every linked printer for an admin: id, name and model, from the
# database, so a slow printer system never holds this up.
get "#{PrintFarm::API_PREFIX}/printers" do
  pf_api_guard do
    token = pf_api_token!
    answer = { 'printers' => PrintFarm::StatusView.printers(PrintFarm::Host.service_space_id, token.user_id) }
    # The version of the plugin this site hands out and the SHA-256 of its
    # file (GET plugin, below), so a plugin can tell it is out of date and
    # check what it fetches. Left out when this server has none to hand out.
    _bytes, version, sha256 = pf_api_plugin
    answer.update('plugin_version' => version, 'plugin_sha256' => sha256) if version
    pf_json 200, answer
  end
end

# The plugin file itself, for a plugin that updates itself: the same bytes for
# every signed-in plugin, with this site's address written in, as the
# downloads on the Set Up OrcaSlicer page hold it (lib/plugin_bundle.rb).
get "#{PrintFarm::API_PREFIX}/plugin" do
  pf_api_guard do
    pf_api_token!
    bytes, = pf_api_plugin
    pf_json 404, 'error' => 'not_found', 'message' => 'This site has no plugin to hand out.' if bytes.nil?
    halt 200, { 'Content-Type' => 'text/x-python; charset=utf-8', 'Cache-Control' => 'no-store' }, bytes
  end
end

# What each printer is doing, from the shared few-second cache.
get "#{PrintFarm::API_PREFIX}/status" do
  pf_api_guard do
    token = pf_api_token!
    pf_json 200, PrintFarm::StatusView.status(PrintFarm::Host.service_space_id, token.user_id)
  end
end

# One printer's camera picture. A member may see the camera of any printer
# listed for them, as in Bambu's own plugin.
get "#{PrintFarm::API_PREFIX}/printers/:id/camera" do
  pf_api_guard do
    token = pf_api_token!
    printer, = PrintFarm::StatusView.listed(PrintFarm::Host.service_space_id, token.user_id)
                                    .find { |entry, _| entry.public_id == params[:id].to_s }
    picture = printer && PrintFarm::StatusView.camera(printer)
    pf_json 404, 'error' => 'not_found', 'message' => 'That printer has no camera picture.' unless picture
    halt 200, { 'Content-Type' => 'image/jpeg', 'Cache-Control' => 'no-store' }, picture
  end
end

# A print. The acceptance rule and its answers are in lib/print_jobs.rb.
post "#{PrintFarm::API_PREFIX}/printers/:id/prints" do
  pf_api_guard do
    token = pf_api_token!
    pf_json(*PrintFarm::PrintJobs.submit(PrintFarm::Host.service_space_id, token.user_id, params[:id], params))
  end
end

# Pause, resume or stop: only the member's own print, while it runs. An admin
# may do so to whatever a printer is running, whoever started it. In order:
#   1. Who may act: a member if the printer is running their own job, an admin
#      if the printer is running anything.
#   2. Otherwise, a Stop for a job of theirs that has not started takes it back
#      from the printer system's queue. Anything else is refused.
#   3. The printer system is told to pause, resume or stop.
#   4. A Stop is noted on the job it stopped, so the job ends as stopped.
post "#{PrintFarm::API_PREFIX}/printers/:id/control" do
  pf_api_guard do
    token = pf_api_token!
    action = pf_api_input['action'].to_s
    unless PrintFarm::PrinterSystem::ACTIONS.include?(action)
      pf_json 400, 'error' => 'bad_request', 'message' => 'The action must be pause, resume or stop.'
    end
    printer = pf_api_printer(params[:id])
    job = printer && PrintFarm::PrintJobs.latest([printer.id])[printer.id]
    status = printer && PrintFarm::StatusView.snapshot['printers'][printer.hub_serial]
    admin = PrintFarm::Host.admin?(token.user_id)
    theirs = job && (admin || job.user_id == token.user_id)
    printing = status && status['online'] && PrintFarm::PrintJobs::RUNNING.include?(status['state'])
    PrintFarm::PrintJobs.catch_up(job, status) if printing && theirs
    running = printing && theirs && job.active? && PrintFarm::PrintJobs.task_matches?(status['task_name'], job)
    unless admin ? printing : running
      # A Stop for the member's own job that is still waiting to start, as when
      # they pressed Cancel while Studio Manager was still sending it, takes it back.
      if action == 'stop' && theirs && job.state == 'submitting'
        begin
          withdrawn = PrintFarm::PrinterSystem.current.withdraw(job.system_ref)
        rescue PrintFarm::PrinterSystem::Error
          pf_json 502, 'error' => 'printer_system', 'message' => 'The print farm could not reach the printer. Try again.'
        end
        if withdrawn
          PrintFarm::PrintJobs.finish(job, 'not_started')
          pf_json 200, 'ok' => true
        end
      end
      pf_json 403, 'error' => 'refused', 'message' => 'You can pause, resume or stop only your own print, while it runs.'
    end
    begin
      PrintFarm::PrinterSystem.current.control(printer.hub_serial, action)
    rescue PrintFarm::PrinterSystem::Refused
      pf_json 403, 'error' => 'refused', 'message' => "The printer did not #{action} the print. It may already have done so."
    rescue PrintFarm::PrinterSystem::Error
      pf_json 502, 'error' => 'printer_system', 'message' => 'The print farm could not reach the printer. Try again.'
    end
    job.update!(:stop_requested => true) if action == 'stop' && running
    pf_json 200, 'ok' => true
  end
end
