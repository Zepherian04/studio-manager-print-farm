# Prints: the acceptance rule (docs/DESIGN.md, "The print rules"), sending an
# accepted print to the printer system, following it, and counting its
# filament when it ends.

require 'fileutils'
require 'json'
require 'securerandom'

module PrintFarm
  module PrintJobs
    DEFAULT_MAX_UPLOAD = 2 * 1024 * 1024 * 1024
    # A job the printer has not picked up by then is given up as not started.
    GIVE_UP_SECONDS = 10 * 60
    # A job Bambuddy has had in its queue this long without starting is taken
    # back. Bambuddy looks at its queue every 30 seconds (lib/bambuddy_client.rb),
    # so by then it has looked three times and the printer was not free.
    QUEUE_SECONDS = 90
    # A printer in one of these states takes a new print.
    READY = %w[IDLE FINISH FAILED].freeze
    RUNNING = %w[PREPARE RUNNING PAUSE].freeze

    # The newest job on each printer, by printer id.
    def self.latest(printer_ids)
      ids = Job.where(:printer_id => printer_ids).group(:printer_id).maximum(:id).values
      Job.where(:id => ids).index_by(&:printer_id)
    end

    # Is the printer running this job? The printer system said, when it took
    # the print, which name the printer would show for it. Bambuddy says only
    # once its queue entry starts: see catch_up.
    def self.task_matches?(task, job)
      !job.task_name.to_s.empty? && task.to_s == job.task_name
    end

    # Brings a job still in Bambuddy's queue up to date, for a request that
    # cannot wait for the reconciler's next run. Bambuddy may run a file sent
    # again under the name of its first run, so until the queue entry is asked,
    # a member's own print that has just started does not look like theirs.
    # Asked only while the printer is running something that is not yet known
    # to be this job. Call it before task_matches?.
    def self.catch_up(job, status)
      return unless RUNNING.include?(status['state']) && job.state == 'submitting' && !job.system_ref.to_s.empty?
      follow_queue(job) unless task_matches?(status['task_name'], job)
    end

    # Checks a print against the acceptance rule and, if it passes, sends it.
    # Returns [HTTP status, JSON body] for the plugin API. The file is deleted
    # from the server whatever happens.
    def self.submit(service_space_id, user_id, public_id, input)
      upload = input['file'].is_a?(Hash) ? input['file'][:tempfile] : nil
      path = nil
      begin
        # Rule 1: the token's member still exists in this shop.
        return [403, { 'error' => 'not_authenticated', 'message' => 'Sign in to continue.' }] if Host.member(user_id).nil?

        # Rule 2: a linked printer whose tool this member may reserve and use.
        # One locked out by hand is found too, and refused as locked out.
        printer, label = StatusView.listed(service_space_id, user_id, :locked_out => true).find { |entry, _| entry.public_id == public_id.to_s }
        return refused('That printer is not in the print farm.') if printer.nil?
        name = printer.orca_name(label)
        tool = Host.tool(printer.resource_id)
        return refused("#{name} is locked out in Studio Manager. Choose another printer.") unless Host.tool_usable?(tool)

        # Rule 3: a reservation on that tool, now.
        reservation = Host.current_reservation(user_id, tool.id)
        if reservation.nil?
          return refused("You have no reservation on #{label} right now. Open Studio Manager in your web browser to reserve it?", true)
        end

        # Rule 4: a sliced file for this printer's model.
        return [400, { 'error' => 'bad_file', 'message' => 'No print file was sent.' }] if upload.nil?
        limit = (Host.config['max_upload_bytes'] || DEFAULT_MAX_UPLOAD).to_i
        return [413, { 'error' => 'too_large', 'message' => 'That file is too large to send.' }] if upload.size > limit
        path = keep(upload)
        plate = input['plate'].to_s =~ /\A[1-9]\d{0,2}\z/ ? input['plate'].to_i : nil
        return [400, { 'error' => 'bad_file', 'message' => 'The plate to print was not given.' }] if plate.nil?
        mapping = ams_mapping(input['ams_mapping'])
        return [400, { 'error' => 'bad_file', 'message' => 'The filament mapping could not be read.' }] if mapping.nil?
        sliced = SlicedFile.read(path, plate)
        unless sliced.for_model?(printer.model)
          return refused("That file was sliced for the #{sliced.model_shown}, but #{name} is a #{printer.model}. Slice it for #{name} and send it again.")
        end

        # Rule 5: it ends before the reservation does.
        if Time.now + sliced.seconds > reservation.end_time
          ends = reservation.end_time.in_time_zone.strftime('%-I:%M %P')
          return refused("This print takes about #{duration(sliced.seconds)}, but your reservation on #{label} ends at #{ends}. Open Studio Manager in your web browser to extend it?", true)
        end

        # Rule 6: the printer is online and free.
        status = StatusView.snapshot['printers'][printer.hub_serial]
        return refused("#{name} is offline. Choose another printer or try again later.") unless status && status['online']
        return refused("#{name} is busy with another print.") unless READY.include?(status['state'])

        # Rule 7: tech approval for a large print, checked last, and beside it
        # the build plate warning, which the member acknowledges with a tick of
        # its own. Neither tick stands for the other. One answer carries both.
        setting = Setting.for(service_space_id)
        reasons = approval_reasons(setting, sliced)
        warning = plate_warning(setting, sliced)
        tech_approved = input['tech_approved'].to_s == 'true'
        plate_acknowledged = input['plate_acknowledged'].to_s == 'true'
        needed = {}
        needed['reasons'] = reasons if reasons.any? && !tech_approved
        needed['plate_warning'] = warning if warning && !plate_acknowledged
        unless needed.empty?
          error = needed.key?('reasons') ? 'tech_approval_needed' : 'plate_check_needed'
          return [409, { 'error' => error }.merge(needed)]
        end

        send_print(service_space_id, user_id, printer, name, reservation, sliced, path, upload_name(input['file']),
                   :plate => plate, :ams_mapping => mapping, :tech_approved => tech_approved && reasons.any?,
                   :options => %w[use_ams bed_leveling flow_cali timelapse].map { |key| [key.to_sym, input[key].to_s == 'true'] }.to_h)
      rescue SlicedFile::Bad => error
        [400, { 'error' => 'bad_file', 'message' => error.message }]
      ensure
        File.delete(path) if path && File.exist?(path)
        upload.close! if upload.respond_to?(:close!)
      end
    end

    # A refusal a reservation would fix (rules 3 and 5) says so with
    # "reserve", and the plugin can offer Studio Manager's reservation page.
    # The plugin shows that sentence in OrcaSlicer's Yes/No box and adds no
    # words of its own, so the sentence must end as the question Yes answers.
    def self.refused(sentence, reserve = false)
      body = { 'error' => 'refused', 'message' => sentence }
      body['reserve'] = true if reserve
      [403, body]
    end

    # The five tech approval checks (sql/005_settings.sql). One sentence, in
    # Studio Manager's words, for each check that is on and that the print
    # trips. A check never refuses a print: it only asks for the tick.
    def self.approval_reasons(setting, sliced)
      reasons = []
      limit = setting.approval_grams
      if setting.check_grams && sliced.grams >= limit
        reasons << "This print uses #{sliced.grams.round} g of filament. Prints of #{limit} g or more need tech approval."
      end
      limit = setting.approval_hours
      hours = sliced.seconds / 3600.0
      if setting.check_hours && hours > limit
        reasons << "This print takes #{format('%.1f', hours).chomp('.0')} hours. Prints longer than #{words(limit, 'hour')} need tech approval."
      end
      limit = setting.approval_colours
      count = sliced.colours.length
      if setting.check_colours && count >= limit
        reasons << "This print uses #{words(count, 'colour')}. Prints with #{words(limit, 'colour')} or more need tech approval."
      end
      limit = setting.approval_materials
      materials = sliced.materials
      if setting.check_materials && materials.length >= limit
        reasons << "This print uses #{words(materials.length, 'material')} (#{materials.join(', ')}). Prints with #{words(limit, 'material')} or more need tech approval."
      end
      if setting.check_products
        codes = sliced.filaments.map { |filament| FilamentCatalog.code_for(filament.code) || '' }.uniq
        names = FilamentCatalog.names(codes + setting.allowed_codes)
        others = codes - setting.allowed_codes
        unless others.empty?
          shown = others.map { |code| code.empty? ? 'a filament with no Bambu code' : names.fetch(code, code) }
          allowed = setting.allowed_codes.map { |code| names.fetch(code, code) }
          rule = allowed.empty? ? 'Every filament needs tech approval.' : "Only #{allowed.join(', ')} can be printed without tech approval."
          reasons << "This print uses #{shown.join(', ')}. #{rule}"
        end
      end
      reasons
    end

    # The build plate warning (sql/008_plate_check.sql): one sentence when the
    # print is sliced for a plate the shop does not list as standard, else nil.
    # A file that does not say which plate is not warned about.
    def self.plate_warning(setting, sliced)
      plate = sliced.plate_type
      return nil unless setting.check_plates && !plate.empty? && !setting.allowed_plate_types.include?(plate)
      name = SlicedFile::PLATE_TYPES.fetch(plate, plate)
      standard = setting.allowed_plate_types.map { |type| "the #{SlicedFile::PLATE_TYPES.fetch(type, type)}" }
      sentence = "This print is sliced for the #{name}, which is not a standard plate here."
      sentence += " The standard plate#{standard.length > 1 ? 's are' : ' is'} #{standard.join(' and ')}." if standard.any?
      sentence + " Make sure the printer has the #{name} on it before it starts."
    end

    def self.words(count, word)
      "#{count} #{count == 1 ? word : word + 's'}"
    end

    # The job row comes first, because its number is the task name the
    # printer system is given.
    def self.send_print(service_space_id, user_id, printer, name, reservation, sliced, path, file_name, plate:, ams_mapping:, tech_approved:, options:)
      # With no mapping, every filament comes from the external spool.
      ams_mapping = Array.new(sliced.filaments.map(&:position).max.to_i + 1, 255) if ams_mapping.empty?
      job = Job.create!(:service_space_id => service_space_id, :user_id => user_id, :printer_id => printer.id,
                        :resource_id => printer.resource_id, :reservation_id => reservation.id,
                        :job_number => (number = SecureRandom.alphanumeric(8).upcase), :task_name => number,
                        :file_name => file_name, :plate => plate,
                        :estimated_seconds => sliced.seconds, :tech_approved => tech_approved, :state => 'submitting',
                        :layer_table => sliced.layer_table && JSON.generate(sliced.layer_table))
      sliced.filaments.each do |filament|
        job.filaments.create!(:position => filament.position, :material => filament.material[0, 64],
                              :color => filament.color[0, 16], :estimated_grams => filament.grams)
      end
      begin
        shown = PrinterSystem.current.start_print(printer.hub_serial, path, :task_name => job.job_number, :plate => plate,
                                                  :ams_mapping => ams_mapping, :options => options) do |ref|
          job.update!(:system_ref => ref)
        end
        job.update!(:task_name => shown.to_s) unless shown.to_s.empty?
      rescue PrinterSystem::Refused
        finish(job, 'not_started')
        return refused("#{name} did not take the print. It may be busy. Try again in a moment.")
      rescue PrinterSystem::Error
        # The printer may have the print after all: the job stays submitting,
        # and the reconciler settles it by its task name, or gives it up.
        return [502, { 'error' => 'printer_system', 'message' => 'The print farm could not confirm that the printer took the print. Check the printer before sending it again.' }]
      end
      # A code the catalog lacks is added, with no name: see lib/filament_catalog.rb.
      sliced.filaments.each { |filament| FilamentCatalog.learn(filament.code, nil, filament.material) }
      [200, { 'job' => job.job_number }]
    end

    # Moves the upload into the module's own folder, where the reconciler
    # removes anything a dead worker left behind.
    def self.keep(upload)
      folder = File.join(Host.config['storage_dir'].to_s, 'uploads')
      FileUtils.mkdir_p(folder, :mode => 0o700)
      path = File.join(folder, SecureRandom.hex(16))
      FileUtils.mv(upload.path, path)
      path
    end

    # OrcaSlicer's AMS mapping: a JSON list of whole numbers, -1 for none. An
    # empty list is accepted: see send_print.
    def self.ams_mapping(text)
      list = JSON.parse(text.to_s)
      list.is_a?(Array) && list.length <= 16 && list.all? { |tray| tray.is_a?(Integer) && tray.between?(-1, 255) } ? list : nil
    rescue JSON::ParserError
      nil
    end

    # The member's own name for the print, shown back to them only.
    def self.upload_name(file)
      name = File.basename(file[:filename].to_s).sub(/(\.gcode)?\.3mf\z/i, '').gsub(/[[:cntrl:]]/, '').strip
      name.empty? ? 'Print' : name[0, 120]
    end

    def self.duration(seconds)
      minutes = (seconds / 60.0).ceil
      hours, minutes = minutes.divmod(60)
      parts = []
      parts << "#{hours} #{hours == 1 ? 'hour' : 'hours'}" if hours > 0
      parts << "#{minutes} #{minutes == 1 ? 'minute' : 'minutes'}" if minutes > 0 || hours.zero?
      parts.join(' ')
    end

    # A job still in the printer system's queue (Bambuddy's, whose reference
    # the job holds). True once it has started, with the name the printer
    # shows taken. One that will not start, or still waits QUEUE_SECONDS after
    # the queue took it and can be withdrawn, ends as not started. The job's
    # last change is when the queue took it: nothing else changes a waiting
    # job, and the time it was made would count a long upload against it. Run
    # by the reconciler, and by catch_up.
    def self.follow_queue(job)
      system = PrinterSystem.current
      begin
        shown = system.queued(job.system_ref)
      rescue PrinterSystem::Refused
        finish(job, 'not_started')
        return false
      end
      if shown
        job.update!(:task_name => shown) unless shown.empty?
        return true
      end
      finish(job, 'not_started') if job.updated_at < Time.now - QUEUE_SECONDS && system.withdraw(job.system_ref)
      false
    rescue PrinterSystem::Error
      # Asked again at the next run.
      false
    end

    # Follows one active job from what its printer reports. Run by the reconciler.
    def self.track(job, status)
      if task_matches?(status['task_name'], job)
        job.state = 'printing' if RUNNING.include?(status['state'])
        # Bambuddy runs a file sent again under the name of its first run, whose
        # end may still show. A job with such a name counts only once it has
        # been seen printing.
        reused = Job.where(:printer_id => job.printer_id, :task_name => job.task_name).where.not(:id => job.id).exists?
        if job.state == 'printing' || !reused
          job.highest_layer = [job.highest_layer, status['layer'].to_i].max
          job.highest_progress = [job.highest_progress, status['progress'].to_i].max
          case status['state']
          when 'FINISH' then finish(job, 'finished')
          when 'FAILED' then finish(job, job.stop_requested ? 'stopped' : 'failed')
          # The end came and went between two looks: the bed has been cleared.
          when 'IDLE' then finish(job, job.highest_progress >= 100 ? 'finished' : 'failed')
          end
        elsif job.created_at < Time.now - GIVE_UP_SECONDS
          finish(job, 'not_started')
        end
      elsif job.state == 'printing'
        # The printer has moved on to something else without the end being seen.
        finish(job, job.stop_requested ? 'stopped' : 'failed')
      elsif job.created_at < Time.now - GIVE_UP_SECONDS
        finish(job, 'not_started')
      end
      job.save! if job.changed?
    end

    # Ends a job and counts its filament.
    def self.finish(job, state)
      job.state = state
      job.ended_at = Time.now
      table = job.layer_table && JSON.parse(job.layer_table)
      job.filaments.each do |filament|
        filament.counted_grams = counted(job, filament, table, state)
        filament.save!
      end
      job.save!
    end

    # A finished print used what the slicer said. One that stopped early used
    # the filament-by-layer table's figure for the last layer it completed.
    # Without a table, the estimate times the highest progress seen, marked
    # approximate.
    def self.counted(job, filament, table, state)
      return filament.estimated_grams if state == 'finished'
      return 0 if state == 'not_started' || (job.highest_layer.zero? && job.highest_progress.zero?)
      key = filament.position.to_s
      if table && job.highest_layer > 0 && table.last[key].to_f > 0
        done = table[[job.highest_layer - 1, table.length - 1].min][key].to_f
        return (filament.estimated_grams * done / table.last[key].to_f).round(2)
      end
      job.approximate = true
      (filament.estimated_grams * job.highest_progress / 100.0).round(2)
    end
  end
end
