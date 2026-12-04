# What OrcaSlicer is told about the printers: the printers list, the status
# answer and the camera picture, all for printers that are on the printer
# system, linked to one of this shop's tools, and on a tool the asking member
# may reserve. A member also keeps the printer their own print is on, and the
# shop's admins are given every linked printer. No answer says which of the
# two the asker is.
#
# Each answer is built here from an allow-list of fields. A field the printer
# system adds later is dropped until someone adds it to FIELDS. Serial
# numbers, addresses, the hub and the tool are never sent. A task name is
# sent only to the member whose job it is.

require 'json'

module PrintFarm
  module StatusView
    # How long the printer system's answer is shared, and how long the plugin
    # is told to wait before asking again.
    STATUS_SECONDS = 3
    CAMERA_SECONDS = 2
    CAMERA_MAX_BYTES = 2 * 1024 * 1024

    FIELDS = %w[online state progress layer total_layers remaining_minutes nozzles bed ams external active errors
                firmware chamber_temp speed_level light fans storage].freeze

    # The printers OrcaSlicer may show this member, each with its tool's label:
    # on the printer system, linked to one of this shop's tools, and on a tool
    # the member may reserve, or one their own print is on, so OrcaSlicer goes
    # on showing it whatever happens to the tool. An admin is shown them all.
    def self.listed(service_space_id, user_id, locked_out: false)
      labels = Hash[Host.tools]
      printers = Printer.in_space(service_space_id).where(:on_hub => true, :resource_id => labels.keys).to_a
      return printers.map { |printer| [printer, labels[printer.resource_id]] } if Host.admin?(user_id)
      allowed = Host.reservable_tool_ids(user_id, printers.map(&:resource_id), :locked_out => locked_out)
      printing = Job.active.where(:user_id => user_id, :printer_id => printers.map(&:id)).pluck(:printer_id)
      printers.select { |printer| allowed.include?(printer.resource_id) || printing.include?(printer.id) }
              .map { |printer| [printer, labels[printer.resource_id]] }
    end

    def self.printers(service_space_id, user_id)
      listed(service_space_id, user_id).map do |printer, label|
        { 'id' => printer.public_id, 'name' => printer.orca_name(label), 'model' => printer.model.to_s }
      end.sort_by { |entry| entry['name'].downcase }
    end

    # The printer system's last answer, shared for a few seconds. With none
    # yet, while another process is still asking, every printer is offline.
    def self.snapshot
      shared = SharedCache.fetch('status.json', STATUS_SECONDS) { JSON.generate(PrinterSystem.current.snapshot) }
      return JSON.parse(shared) if shared
      { 'printers' => {}, 'problems' => ['The printer system has not answered yet.'], 'answered' => [] }
    end

    def self.status(service_space_id, user_id)
      reported = snapshot['printers']
      listed = listed(service_space_id, user_id).map(&:first)
      latest = PrintJobs.latest(listed.map(&:id))
      entries = listed.map do |printer|
        status = reported[printer.hub_serial]
        next { 'id' => printer.public_id, 'online' => false } unless status && status['online']
        job = latest[printer.id]
        PrintJobs.catch_up(job, status) if job && job.user_id == user_id
        mine = !job.nil? && job.user_id == user_id && PrintJobs.task_matches?(status['task_name'], job)
        { 'id' => printer.public_id }.merge(status.slice(*FIELDS))
                                      .merge('mine' => mine, 'job_name' => mine ? job.file_name : nil)
      end
      { 'interval' => STATUS_SECONDS, 'printers' => entries }
    end

    # The printer's camera picture, or nil. Shared for a moment, so many
    # viewers cost one request to the printer system.
    def self.camera(printer)
      picture = SharedCache.fetch("camera-#{printer.public_id}.jpg", CAMERA_SECONDS) do
        bytes = PrinterSystem.current.camera(printer.hub_serial).to_s
        jpeg?(bytes) && bytes.bytesize <= CAMERA_MAX_BYTES ? bytes : ''
      end
      picture.to_s.empty? ? nil : picture
    end

    def self.jpeg?(bytes)
      bytes.byteslice(0, 3) == "\xFF\xD8\xFF".b
    end
  end
end
