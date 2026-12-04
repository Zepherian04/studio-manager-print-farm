# Reads what Studio Manager needs from a sliced .gcode.3mf file: which printer
# model it was sliced for, how long it takes, the filaments it uses and their
# grams, and the filament-by-layer table (docs/DESIGN.md,
# "Filament"). The figures come from the file on the server.
# Nothing the plugin says about them is used.
#
# OrcaSlicer 2.5.1 writes, for each sliced plate:
#   Metadata/slice_info.config        XML: the plate's index, "prediction"
#                                     (seconds), "printer_model_id", and one
#                                     <filament> for each filament, with type,
#                                     colour, used_g and tray_info_idx (its
#                                     Bambu code, such as GFA00)
#   Metadata/project_settings.config  JSON, with "printer_model", and for each
#                                     filament its "filament_type"
#   Metadata/plate_N.json             JSON, with "bed_type": the build plate the
#                                     plate was sliced for, as in PLATE_TYPES
#   Metadata/plate_N.gcode            the G-code. "M73 L<n>" starts layer n,
#                                     the number the printer reports; "T<n>"
#                                     switches to filament n + 1; extrusion is
#                                     in E, in millimetres of filament
# The archive is opened through lib/archive.rb only.

require 'json'
require 'rexml/document'

module PrintFarm
  class SlicedFile
    # The file is not one OrcaSlicer sliced, or not the plate it names.
    class Bad < StandardError; end

    NOT_SLICED = 'That file is not a sliced print file. In OrcaSlicer, slice the plate and send it again.'.freeze
    SMALL_ENTRY = 4 * 1024 * 1024
    # More than any real print has. A file past these is refused, so a small
    # crafted file cannot make the table or the mapping enormous.
    MAX_LAYERS = 100_000
    MAX_FILAMENTS = 64
    # position is the filament's number in the file, from 0. material is
    # OrcaSlicer's own type for it, such as PLA. code is its Bambu code.
    Filament = Struct.new(:position, :material, :color, :grams, :code)

    # slice_info.config writes a support material's type with -S, which
    # OrcaSlicer's filament_type does not (libslic3r/PrintConfig.cpp).
    SUPPORT_TYPES = { 'PLA-S' => 'PLA', 'PA-S' => 'PA' }.freeze

    # OrcaSlicer's build plates: the name a sliced file gives each in
    # plate_N.json (libslic3r/PrintConfig.hpp, bed_type_to_gcode_string), and
    # the name OrcaSlicer shows in its plate menu (PrintConfig.cpp, the
    # enum_labels of curr_bed_type).
    PLATE_TYPES = {
      'textured_plate' => 'Textured PEI Plate',
      'cool_plate' => 'Smooth Cool Plate',
      'textured_cool_plate' => 'Textured Cool Plate',
      'eng_plate' => 'Engineering Plate',
      'hot_plate' => 'Smooth High Temp Plate',
      'supertack_plate' => 'Cool Plate (SuperTack)'
    }.freeze

    attr_reader :seconds, :filaments, :layer_table, :plate_type

    def self.read(path, plate)
      new(path, plate)
    rescue Archive::TooLarge
      raise Bad, 'That file is too large to read. Slice a smaller plate and send it again.'
    rescue Archive::Bad, REXML::ParseException, JSON::ParserError
      raise Bad, NOT_SLICED
    end

    def initialize(path, plate)
      info = plate_info(Archive.read(path, 'Metadata/slice_info.config', SMALL_ENTRY), plate)
      text = Archive.read(path, 'Metadata/project_settings.config', SMALL_ENTRY)
      settings = text ? JSON.parse(text) : {}
      settings = {} unless settings.is_a?(Hash)
      @printer_model = settings['printer_model'].to_s
      @model_id = meta(info, 'printer_model_id')
      elements = info.get_elements('filament')
      raise Bad, NOT_SLICED if elements.length > MAX_FILAMENTS
      @filaments = elements.map { |element| filament(element.attributes, settings) }
                                                 .select { |filament| filament.grams > 0 }
      @seconds = meta(info, 'prediction').to_i
      # A plate file that cannot be read says nothing, as a missing one does.
      plate_settings = JSON.parse(Archive.read(path, "Metadata/plate_#{plate}.json", SMALL_ENTRY) || '{}') rescue {}
      @plate_type = plate_settings.is_a?(Hash) ? plate_settings['bed_type'].to_s : ''
      found = Archive.each_line(path, "Metadata/plate_#{plate}.gcode") { |line| gcode_line(line) }
      raise Bad, "That file has no sliced plate #{plate}. In OrcaSlicer, slice the plate and send it again." unless found
      finish_table
    end

    # Sliced for this printer's model? The printer system gives the model as a
    # name ("X1E") or a code. OrcaSlicer's file gives a code, or a full name
    # such as "Bambu Lab X1E".
    def for_model?(model)
      model = model.to_s.strip.downcase
      return false if model.empty?
      [@model_id.downcase, @printer_model.downcase].include?(model) || @printer_model.downcase.end_with?(" #{model}")
    end

    def model_shown
      @printer_model.empty? ? @model_id : @printer_model
    end

    def grams
      @filaments.sum(&:grams)
    end

    def colours
      @filaments.map { |filament| filament.color.upcase }.uniq
    end

    def materials
      @filaments.map(&:material).uniq
    end

    private

    def filament(attributes, settings)
      position = attributes['id'].to_i - 1
      raise Bad, NOT_SLICED unless position.between?(0, MAX_FILAMENTS - 1)
      material = Array(settings['filament_type'])[position].to_s
      material = SUPPORT_TYPES.fetch(attributes['type'].to_s, attributes['type'].to_s) if material.empty?
      Filament.new(position, material, attributes['color'].to_s.delete('#'), attributes['used_g'].to_f,
                   attributes['tray_info_idx'].to_s)
    end

    def plate_info(xml, plate)
      raise Bad, NOT_SLICED if xml.nil?
      found = REXML::Document.new(xml).get_elements('config/plate').find { |element| meta(element, 'index') == plate.to_s }
      raise Bad, "That file has no sliced plate #{plate}. In OrcaSlicer, slice the plate and send it again." if found.nil?
      found
    end

    def meta(element, key)
      found = element.get_elements('metadata').find { |item| item.attributes['key'] == key }
      found ? found.attributes['value'].to_s : ''
    end

    # Builds the filament-by-layer table one G-code line at a time: entry n
    # holds, for each filament, the millimetres pushed out by the end of layer
    # n (entry 0 is everything before the first layer). Also reads the time
    # estimate from the header if slice_info.config had none.
    def gcode_line(line)
      @totals ||= Hash.new(0.0)
      @table ||= []
      @before_first_tool ||= 0.0
      @last_e ||= 0.0
      if line.start_with?('M73 L')
        layer = line[5..-1].to_i
        # Layers come one at a time.
        raise Bad, NOT_SLICED if layer > @table.length + 1 || layer > MAX_LAYERS
        @table << rounded while @table.length < layer
      elsif line =~ /\AT(\d+)/
        number = Regexp.last_match(1).to_i
        return if number >= 255 # T255 and T1000 are not filaments
        @tool = number
        @totals[@tool] += @before_first_tool
        @before_first_tool = 0.0
      elsif line.start_with?('M82')
        @absolute = true
      elsif line.start_with?('M83')
        @absolute = false
      elsif line =~ /\AG92\b[^;]*\bE(-?[\d.]+)/
        @last_e = Regexp.last_match(1).to_f
      elsif line =~ /\AG[0-3]\s[^;]*\bE(-?[\d.]+)/
        extruded(Regexp.last_match(1).to_f)
      elsif @seconds.zero? && line =~ /\A; total estimated time: (.*)/
        @seconds = duration(Regexp.last_match(1))
      end
    end

    def extruded(value)
      amount = @absolute ? value - @last_e : value
      @last_e = value if @absolute
      if @tool.nil?
        @before_first_tool += amount
      else
        @totals[@tool] += amount
      end
    end

    # A file with no layer marks gets no table, and its prints are counted
    # the approximate way.
    def finish_table
      @totals ||= Hash.new(0.0)
      @layer_table = @table.nil? || @table.empty? ? nil : @table << rounded
    end

    # Until the first "T", the file uses the filament it starts with. A file
    # with one filament never switches, so that is its first listed one.
    def rounded
      totals = @totals.dup
      totals[@filaments.first.position] += @before_first_tool.to_f if @tool.nil? && @filaments.any?
      Hash[totals.map { |position, mm| [position.to_s, mm.round(1)] }]
    end

    # "1d 2h 10m 9s" as seconds.
    def duration(text)
      { 'd' => 86_400, 'h' => 3600, 'm' => 60, 's' => 1 }.sum { |unit, size| text[/(\d+)#{unit}/, 1].to_i * size }
    end
  end
end
