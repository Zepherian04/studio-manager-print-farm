# The print farm's settings page: the filament notice, the five tech approval
# checks, the build plate warning, and what happens to a print started at the
# printer. Studio Manager applies the checks and the warning when a print is
# sent, and the reconciler the last setting.
#
# The permission check for everything under /admin/print-farm is in pages.rb.

module PrintFarm
  SETTINGS_PAGE = '/admin/print-farm/settings/'.freeze

  # The numbers on the page: the field, its label in a sentence, and whether it
  # may be left empty.
  SETTING_NUMBERS = {
    'notice_grams' => ['The filament notice threshold', false],
    'rolling_days' => ['The rolling period', true],
    'approval_grams' => ['The grams check', false],
    'approval_hours' => ['The hours check', false],
    'approval_colours' => ['The colours check', false],
    'approval_materials' => ['The materials check', false]
  }.freeze
  SETTING_SWITCHES = %w[check_grams check_hours check_colours check_materials check_products check_plates].freeze
  # What happens to a print started at the printer (sql/007_local_prints.sql),
  # and how the page says it.
  SETTING_LOCAL_PRINTS = {
    'never' => 'Never stop them',
    'without_reservation' => 'Stop them unless someone has the printer reserved at that moment',
    'always' => 'Always stop them'
  }.freeze
end

get '/admin/print-farm/settings/?' do
  pf_require_login
  pf_breadcrumb('Admin', '/admin/')
  pf_breadcrumb('Print Farm', '/admin/print-farm/')
  pf_breadcrumb('Settings')
  filaments = PrintFarm::Filament.order(:material, :name).to_a.group_by(&:material)
  pf_page :settings, :setting => PrintFarm::Setting.for(PrintFarm::Host.service_space_id), :filaments => filaments,
                     :form_token => pf_form_token
end

post '/admin/print-farm/settings/?' do
  pf_require_login
  pf_check_form_token!
  setting = PrintFarm::Setting.for(PrintFarm::Host.service_space_id)
  problems = []
  PrintFarm::SETTING_NUMBERS.each do |field, (label, may_be_empty)|
    value = params[field].to_s.strip
    if value.empty? && may_be_empty
      setting[field] = nil
    elsif value =~ /\A\d{1,7}\z/ && value.to_i >= 1
      setting[field] = value.to_i
    else
      problems << "#{label} must be a whole number of 1 or more#{may_be_empty ? ', or empty' : ''}."
    end
  end
  PrintFarm::SETTING_SWITCHES.each { |field| setting[field] = params[field].to_s == '1' }
  known = PrintFarm::Filament.pluck(:code)
  setting.allowed_products = (Array(params['allowed_products']).map(&:to_s) & known).join(',')
  setting.allowed_plates = (Array(params['allowed_plates']).map(&:to_s) & PrintFarm::SlicedFile::PLATE_TYPES.keys).join(',')
  rule = params['local_prints'].to_s
  setting.local_prints = rule if PrintFarm::SETTING_LOCAL_PRINTS.key?(rule)
  if problems.empty?
    setting.save!
    pf_flash(:success, 'Settings Saved', 'The print farm settings have been saved.')
  else
    pf_flash(:danger, 'Settings Not Saved', problems.join(' '))
  end
  redirect PrintFarm::SETTINGS_PAGE
end
