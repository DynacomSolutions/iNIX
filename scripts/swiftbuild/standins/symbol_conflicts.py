"""Static members that clash with an asset symbol in the `--generate-swift-asset-symbol-extensions YES` file (4.INIX-569).

Measured: every candidate member name of NSColor, UIColor, Color, NSImage and UIImage (scripts/assets/symbol_candidates_569.txt, 1293 names from the
Xcode 27 SDK headers and Swift interfaces) as a colour set and as an image set (examples/asset-oracle{,-xcode27}/c569/y_colours, y_images: iOS 17.0,
iOS 15.0 and macOS 14.0). The lists are the same on Xcode 26.0 and 27.0 and on the three forms. ShapeStyle takes the Color list; NSImage has none."""
CONFLICTS = {
    "NSColor": frozenset('alternatingContentBackgroundColors black blue brown clear controlAlternatingRowBackgroundColors cyan darkGray gray green lightGray magenta orange purple red scrubberTexturedBackground systemBlue systemBrown systemCyan systemGray systemGreen systemIndigo systemMint systemOrange systemPink systemPurple systemRed systemTeal systemYellow white yellow'.split()),
    "UIColor": frozenset('black blue brown clear cyan darkGray darkText gray green groupTableViewBackground label lightGray lightText link magenta opaqueSeparator orange placeholderText purple quaternaryLabel quaternarySystemFill red secondaryLabel secondarySystemBackground secondarySystemFill secondarySystemGroupedBackground separator systemBackground systemBlue systemBrown systemCyan systemFill systemGray systemGray2 systemGray3 systemGray4 systemGray5 systemGray6 systemGreen systemGroupedBackground systemIndigo systemMint systemOrange systemPink systemPurple systemRed systemTeal systemYellow tertiaryLabel tertiarySystemBackground tertiarySystemFill tertiarySystemGroupedBackground white yellow'.split()),
    "Color": frozenset('black blue brown clear cyan gray green indigo mint orange pink primary purple red secondary teal transferRepresentation white yellow'.split()),
    "UIImage": frozenset('actions add checkmark remove strokedCheckmark'.split()),
    "NSImage": frozenset(''.split()),
}
