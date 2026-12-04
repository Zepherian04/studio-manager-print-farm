# The reconciler: run from cron every minute (scripts/reconcile.rb). Each run
#   - brings the printer list up to date with the printer system,
#   - adds any filament code the printers report that the catalog lacks,
#   - follows every print still running, and ends and counts those that ended,
#   - stops a print started at the printer, if the Settings page says to,
#   - removes any upload a worker that died mid-request left behind.

require 'fileutils'

module PrintFarm
  module Reconciler
    UPLOAD_MAX_AGE = 10 * 60

    def self.run(service_space_id)
      PrinterRegistry.refresh(service_space_id)
      reported = StatusView.snapshot['printers']
      reported.each_value do |status|
        (status['filaments_seen'] || {}).each { |code, (name, material)| FilamentCatalog.learn(code, name, material) }
      end
      jobs = Job.in_space(service_space_id).active.to_a
      printers = Printer.where(:id => jobs.map(&:printer_id)).index_by(&:id)
      jobs.each do |job|
        # A job waiting in a queue is followed there until it starts. One the
        # queue cannot be asked about for GIVE_UP_SECONDS goes on to be given
        # up below, like any job that never started.
        waiting = job.state == 'submitting' && !job.system_ref.to_s.empty? && !PrintJobs.follow_queue(job)
        next if waiting && (!job.active? || job.created_at >= Time.now - PrintJobs::GIVE_UP_SECONDS)
        printer = printers[job.printer_id]
        status = printer && reported[printer.hub_serial]
        if status && status['online']
          PrintJobs.track(job, status)
        elsif job.state == 'submitting' && job.created_at < Time.now - PrintJobs::GIVE_UP_SECONDS
          PrintJobs.finish(job, 'not_started')
        end
      end
      Dir.glob(File.join(Host.config['storage_dir'].to_s, 'uploads', '*')).each do |path|
        File.delete(path) if File.file?(path) && Time.now - File.mtime(path) > UPLOAD_MAX_AGE
      end
      stop_local_prints(service_space_id, reported)
    end

    # Stops a print started at a linked printer, as the Settings page says
    # (sql/007_local_prints.sql). Left alone: a printer with a job Studio
    # Manager sent still open, and a print whose name is empty or is the name
    # of any job Studio Manager sent that printer (its own print, or a reprint
    # of one from the screen). So a print Studio Manager sent is not stopped
    # even if its job was closed early, while the printer reports the name it
    # was given. Runs after the
    # jobs above, which close the jobs that ended. An unlinked printer is not
    # the farm's.
    def self.stop_local_prints(service_space_id, reported)
      rule = Setting.for(service_space_id).local_prints
      return unless %w[without_reservation always].include?(rule)
      busy = Job.in_space(service_space_id).active.pluck(:printer_id)
      Printer.in_space(service_space_id).where(:on_hub => true).where.not(:resource_id => nil)
             .where.not(:id => busy).each do |printer|
        status = reported[printer.hub_serial]
        next unless status && status['online'] && PrintJobs::RUNNING.include?(status['state'])
        task = status['task_name'].to_s
        next if task.empty? || Job.where(:printer_id => printer.id, :task_name => task).exists?
        next if rule == 'without_reservation' && Host.reservations_now(printer.resource_id).exists?
        PrinterSystem.current.control(printer.hub_serial, 'stop')
        warn "print farm: stopped a print started at the printer on #{printer.shown_name}"
      rescue PrinterSystem::Error => error
        warn "print farm: could not stop the print started at the printer on #{printer.shown_name}: #{error.class}"
      end
    end
  end
end
