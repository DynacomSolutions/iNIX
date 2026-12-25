Pod::Spec.new do |s|
  s.name         = 'ProbeKit'
  s.version      = '1.0.0'
  s.summary      = 'iNIX 10.INIX-794 sample pod'
  s.homepage     = 'https://github.com/DynacomSolutions/iNIX'
  s.license      = { :type => 'Proprietary', :text => 'iNIX sample' }
  s.author       = 'iNIX'
  s.source       = { :git => 'https://github.com/DynacomSolutions/iNIX.git', :tag => s.version.to_s }
  s.platform     = :ios, '16.0'
  s.swift_version = '5.0'
  s.source_files = 'Sources/*.swift'
end
