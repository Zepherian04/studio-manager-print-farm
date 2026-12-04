# A member's print farm filament: the counted grams of their prints that
# ended inside the rolling period, by material, against the notice threshold.
# Shown to the member on their home page. Never sent to OrcaSlicer.

require 'active_support/number_helper'

module PrintFarm
  module FilamentUsage
    def self.for_member(service_space_id, user_id)
      setting = Setting.for(service_space_id)
      jobs = Job.in_space(service_space_id).where(:user_id => user_id).where.not(:ended_at => nil)
      jobs = jobs.where('ended_at >= ?', Time.now - setting.rolling_days * 86_400) if setting.rolling_days
      by_material = JobFilament.where(:job_id => jobs.select(:id)).group(:material).sum(:counted_grams)
                               .map { |material, grams| [material, grams.to_f.round] }.reject { |_, grams| grams.zero? }
                               .sort_by { |material, grams| [-grams, material] }
      { :total => by_material.sum { |_, grams| grams }, :by_material => by_material,
        :threshold => setting.notice_grams, :days => setting.rolling_days }
    end

    def self.grams(number)
      "#{ActiveSupport::NumberHelper.number_to_delimited(number)} g"
    end
  end
end
