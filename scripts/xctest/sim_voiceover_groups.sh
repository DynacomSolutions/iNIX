#!/bin/bash
# 2.INIX-506: set the VoiceOver Navigation Style of simulator $1 to Groups (1; 0 is Flat), which XCUIVoiceOverService.moveIn and moveOut require.
# Run it after `simctl boot` and before the first test that enables VoiceOver. Runs on the macOS VM only.
xcrun simctl spawn "$1" defaults write com.apple.VoiceOverTouch AXSVoiceOverNavigationStyle -int 1 && xcrun simctl spawn "$1" defaults read com.apple.VoiceOverTouch AXSVoiceOverNavigationStyle
