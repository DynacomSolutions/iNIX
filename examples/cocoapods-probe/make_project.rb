# 10.INIX-794: writes PodProbe.xcodeproj (one iOS app target) with the xcodeproj gem that CocoaPods uses; run: ruby make_project.rb DIR
require 'xcodeproj'
dir = ARGV.fetch(0)
path = File.join(dir, 'PodProbe.xcodeproj')
p = Xcodeproj::Project.new(path)
t = p.new_target(:application, 'PodProbe', :ios, '16.0')
g = p.main_group.new_group('PodProbe', 'PodProbe')
t.add_file_references([g.new_reference('PodProbeApp.swift')])
t.build_configurations.each do |c|
  s = c.build_settings
  s['PRODUCT_BUNDLE_IDENTIFIER'] = 'dev.inix.pod-probe'
  s['PRODUCT_NAME'] = '$(TARGET_NAME)'
  s['GENERATE_INFOPLIST_FILE'] = 'YES'
  s['INFOPLIST_KEY_UILaunchScreen_Generation'] = 'YES'
  s['SWIFT_VERSION'] = '5.0'
  s['CODE_SIGNING_ALLOWED'] = 'NO'
  s['MARKETING_VERSION'] = '1.0'
  s['CURRENT_PROJECT_VERSION'] = '1'
end
p.save
