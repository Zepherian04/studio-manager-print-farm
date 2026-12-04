# The print farm's reconciler. Run it from Studio Manager's own folder, as
# Studio Manager's scripts are run, once a minute from cron:
#
#   * * * * * cd /path/to/studio-manager && flock -n /tmp/print-farm-reconcile.lock \
#       bundle exec ruby /path/to/studio-manager-module/scripts/reconcile.rb
#
# flock skips a run while the previous one is still going.

require 'bundler/setup'
$LOAD_PATH.unshift(Dir.pwd)
require_relative '../init'

exit 0 unless PrintFarm.load_all(false)
PrintFarm::Reconciler.run(PrintFarm::Host.service_space_id)
