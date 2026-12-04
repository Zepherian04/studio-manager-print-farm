# The staff page that lists every printer the hubs report and links each one to
# the tool members reserve.
#
# The permission check for everything under /admin/print-farm is in pages.rb.

get '/admin/print-farm/printers/?' do
  pf_require_login
  pf_breadcrumb('Admin', '/admin/')
  pf_breadcrumb('Print Farm', '/admin/print-farm/')
  pf_breadcrumb('Printers')

  space = PrintFarm::Host.service_space_id
  problems, live = PrintFarm::PrinterRegistry.refresh(space)
  problems.each { |sentence| pf_flash(:warning, 'Printers Not Reached', "#{sentence} The list below is what it reported last time.") }

  tool_labels = Hash[PrintFarm::Host.tools]
  printers = PrintFarm::Printer.in_space(space).to_a.sort_by { |printer| printer.shown_name.downcase }

  pf_page :printers, :printers => printers, :live => live, :tool_labels => tool_labels
end

get '/admin/print-farm/printers/:id/edit/?' do
  pf_require_login
  printer = PrintFarm::Printer.in_space(PrintFarm::Host.service_space_id).find_by(:id => params[:id])
  raise Sinatra::NotFound if printer.nil?

  pf_breadcrumb('Admin', '/admin/')
  pf_breadcrumb('Print Farm', '/admin/print-farm/')
  pf_breadcrumb('Printers', '/admin/print-farm/printers/')
  pf_breadcrumb(printer.shown_name)

  taken = PrintFarm::Printer.in_space(PrintFarm::Host.service_space_id)
                            .where.not(:id => printer.id).where.not(:resource_id => nil)
                            .pluck(:resource_id)
  tools = PrintFarm::Host.tools.reject { |id, _label| taken.include?(id) }

  pf_page :printer_edit, :printer => printer, :tools => tools, :form_token => pf_form_token
end

post '/admin/print-farm/printers/:id/edit/?' do
  pf_require_login
  pf_check_form_token!
  space = PrintFarm::Host.service_space_id
  printer = PrintFarm::Printer.in_space(space).find_by(:id => params[:id])
  raise Sinatra::NotFound if printer.nil?

  back = "/admin/print-farm/printers/#{printer.id}/edit/"

  chosen = params[:resource_id].to_s.strip
  if chosen.empty?
    printer.resource_id = nil
  else
    tool = PrintFarm::Host.tool(chosen.to_i)
    if tool.nil?
      pf_flash(:danger, 'Tool Not Found', 'That tool is not one of this shop\'s tools.')
      redirect back
    end
    already = PrintFarm::Printer.in_space(space).where(:resource_id => tool.id).where.not(:id => printer.id).first
    unless already.nil?
      pf_flash(:danger, 'Tool Already Linked', "That tool is already linked to the printer #{already.shown_name}. Unlink it there first.")
      redirect back
    end
    printer.resource_id = tool.id
  end

  name = params[:display_name].to_s.strip[0, 255]
  # Empty means: use the name on the printer system, as it is now.
  printer.display_name = name.empty? ? nil : name
  printer.save!

  pf_flash(:success, 'Printer Saved', "#{printer.shown_name} has been saved.")
  redirect '/admin/print-farm/printers/'
end
