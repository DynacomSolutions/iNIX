#import "ParityRunner.h"
#import "ReleaseTargetsLogic.h"

@interface PRDropView : NSView
@property (copy, nonatomic, nullable) void (^onDropPaths)(NSArray<NSString *> *paths);
@end

@implementation PRDropView

- (instancetype)initWithFrame:(NSRect)frameRect {
    self = [super initWithFrame:frameRect];
    if (self) {
        [self registerForDraggedTypes:@[NSPasteboardTypeFileURL]];
    }
    return self;
}

- (NSDragOperation)draggingEntered:(id<NSDraggingInfo>)sender {
    (void)sender;
    return NSDragOperationCopy;
}

- (BOOL)performDragOperation:(id<NSDraggingInfo>)sender {
    NSPasteboard *pb = [sender draggingPasteboard];
    NSArray<NSURL *> *urls = [pb readObjectsForClasses:@[[NSURL class]]
                                               options:@{ NSPasteboardURLReadingFileURLsOnlyKey: @YES }];
    NSMutableArray<NSString *> *paths = [NSMutableArray array];
    for (NSURL *u in urls) {
        if (u.path.length > 0) {
            [paths addObject:u.path];
        }
    }
    if (paths.count > 0 && self.onDropPaths) {
        self.onDropPaths(paths);
        return YES;
    }
    return NO;
}

@end

@interface PRAppDelegate () <NSTableViewDataSource, NSTableViewDelegate>
@property (strong, nonatomic) NSMutableArray<PRCheckResult *> *results;
@property (strong, nonatomic) NSMutableArray<PRTargetItem *> *targetItems;
@property (copy, nonatomic) NSArray<NSString *> *lastRunTargetPaths;
@property (assign, nonatomic) BOOL isSyncingReleases;
@property (assign, nonatomic) BOOL runQueuedAfterSync;
@property (assign, nonatomic) BOOL isDownloadingTargets;
@property (copy, nonatomic, nullable) NSString *activeRunStatusText;
@property (copy, nonatomic, nullable) NSString *releaseSyncStatusText;
@property (strong, nonatomic) NSTextField *titleLabel;
@property (strong, nonatomic) NSTextField *subtitleLabel;
@property (strong, nonatomic) NSPopUpButton *languagePopup;
@property (strong, nonatomic) NSTextField *targetLabel;
@property (strong, nonatomic) NSTextField *targetCountLabel;
@property (strong, nonatomic) NSTextField *targetSyncLabel;
@property (strong, nonatomic) NSTextField *dropHintLabel;
@property (strong, nonatomic) NSScrollView *targetsScroll;
@property (strong, nonatomic) NSTableView *targetsTable;
@property (strong, nonatomic) NSButton *addTargetsButton;
@property (strong, nonatomic) NSButton *removeTargetsButton;
@property (strong, nonatomic) NSButton *selectAllTargetsButton;
@property (strong, nonatomic) NSButton *clearTargetsButton;
@property (strong, nonatomic) NSButton *syncReleasesButton;
@property (strong, nonatomic) NSButton *quarantineCheckbox;
@property (strong, nonatomic) NSButton *runButton;
@property (strong, nonatomic) NSProgressIndicator *runSpinner;
@property (strong, nonatomic) NSButton *jsonCopyButton;
@property (strong, nonatomic) NSButton *exportButton;
@property (copy, nonatomic, nullable) NSDictionary<NSString *, id> *cachedHostMetadata;
@property (assign, nonatomic) BOOL hasCompletedRun;
@property (strong, nonatomic) NSTextField *summaryLabel;
@property (strong, nonatomic) NSStackView *checksStack;
@property (strong, nonatomic) NSScrollView *checksScroll;
@property (strong, nonatomic) NSTextField *versionLabel;
@property (strong, nonatomic) NSTextField *updateStatusLabel;
@property (strong, nonatomic) NSButton *updateButton;
@property (assign, nonatomic) PRUpdateState updateState;
@property (strong, nonatomic, nullable) PRUpdateRelease *availableUpdate;
@property (copy, nonatomic, nullable) NSString *updateDetailText;
@property (strong, nonatomic) PRAppVersion *currentVersion;
@end

@implementation PRAppDelegate

- (instancetype)init {
    self = [super init];
    if (self) {
        _language = PRLanguageEnGB;
        _results = [[PRRunner defaultChecks] mutableCopy];
        _targetItems = [NSMutableArray array];
        _lastRunTargetPaths = @[];
        _isSyncingReleases = NO;
        _runQueuedAfterSync = NO;
        _isDownloadingTargets = NO;
        _activeRunStatusText = nil;
        _releaseSyncStatusText = nil;
        _runQuarantineProbe = YES;
        _isRunning = NO;
        _hasCompletedRun = NO;
        _cachedHostMetadata = nil;
        _updateState = PRUpdateStateIdle;
        _currentVersion = [PRAppVersion currentBundleVersion];
    }
    return self;
}

- (NSArray<NSString *> *)selectedTargetPaths {
    NSMutableArray<NSString *> *paths = [NSMutableArray array];
    for (PRTargetItem *item in self.targetItems) {
        if (item.selected && item.localPath.length > 0 && ![paths containsObject:item.localPath]) {
            [paths addObject:item.localPath];
        }
    }
    return paths;
}

- (NSUInteger)selectedTargetCount {
    NSUInteger count = 0;
    for (PRTargetItem *item in self.targetItems) {
        if (item.selected) count++;
    }
    return count;
}

- (void)syncLegacyTargetPath {
    NSArray<NSString *> *paths = [self selectedTargetPaths];
    self.targetPath = paths.firstObject;
}

- (void)addLocalTargetPaths:(NSArray<NSString *> *)paths {
    BOOL changed = NO;
    for (NSString *path in paths) {
        if (path.length == 0) continue;
        NSString *ext = path.pathExtension.lowercaseString;
        if (!PRRelIsAllowedKind(ext.UTF8String)) continue;

        BOOL duplicate = NO;
        for (PRTargetItem *existing in self.targetItems) {
            if (PRRelShouldDeduplicate(NULL, existing.localPath.UTF8String,
                                       NULL, path.UTF8String)) {
                existing.selected = YES;
                duplicate = YES;
                changed = YES;
                break;
            }
        }
        if (duplicate) continue;

        PRTargetItem *item = [[PRTargetItem alloc] init];
        item.targetID = [NSString stringWithFormat:@"local:%@", path];
        item.displayName = path.lastPathComponent ?: path;
        item.kind = ext;
        item.source = PRTargetSourceLocal;
        item.status = PRTargetStatusReady;
        item.selected = YES;
        item.localPath = path;
        item.verifySha256Sums = NO;
        [self.targetItems addObject:item];
        changed = YES;
    }
    if (changed) {
        [self sortTargetItems];
        [self syncLegacyTargetPath];
        [self.targetsTable reloadData];
        [self updateTargetControlsLocalization];
    }
}

- (void)mergeRemoteTargetItems:(NSArray<PRTargetItem *> *)remoteItems {
    NSMutableDictionary<NSString *, NSNumber *> *selectionByID = [NSMutableDictionary dictionary];
    NSMutableArray<PRTargetItem *> *keptLocals = [NSMutableArray array];
    for (PRTargetItem *item in self.targetItems) {
        if (item.source == PRTargetSourceLocal) {
            [keptLocals addObject:item];
        } else if (item.targetID.length > 0) {
            selectionByID[item.targetID] = @(item.selected);
        }
    }

    NSMutableArray<PRTargetItem *> *merged = [keptLocals mutableCopy];
    for (PRTargetItem *remote in remoteItems) {
        BOOL duplicate = NO;
        for (PRTargetItem *existing in merged) {
            if (PRRelShouldDeduplicate(existing.targetID.UTF8String,
                                       existing.localPath.UTF8String,
                                       remote.targetID.UTF8String,
                                       remote.localPath.UTF8String)) {
                duplicate = YES;
                break;
            }
        }
        if (duplicate) continue;
        NSNumber *prevSel = remote.targetID.length > 0 ? selectionByID[remote.targetID] : nil;
        if (prevSel != nil) {
            remote.selected = prevSel.boolValue;
        }
        [merged addObject:remote];
    }

    self.targetItems = merged;
    [self sortTargetItems];
    [self syncLegacyTargetPath];
    [self.targetsTable reloadData];
    [self updateTargetControlsLocalization];
}

- (void)sortTargetItems {
    [self.targetItems sortUsingComparator:^NSComparisonResult(PRTargetItem *a, PRTargetItem *b) {
        if (a.source != b.source) {
            return a.source < b.source ? NSOrderedAscending : NSOrderedDescending;
        }
        int ra = PRRelTargetSortRank(a.kind.UTF8String);
        int rb = PRRelTargetSortRank(b.kind.UTF8String);
        if (ra != rb) return ra < rb ? NSOrderedAscending : NSOrderedDescending;
        return [a.displayName localizedStandardCompare:b.displayName];
    }];
}

- (void)buildMainMenu {
    NSMenu *menubar = [[NSMenu alloc] init];
    NSMenuItem *appMenuItem = [[NSMenuItem alloc] init];
    [menubar addItem:appMenuItem];
    [NSApp setMainMenu:menubar];

    NSMenu *appMenu = [[NSMenu alloc] init];
    [appMenu addItemWithTitle:[PRLocalizer text:@"menu.run" language:self.language]
                       action:@selector(runAllChecks:)
                keyEquivalent:@"r"];
    [appMenu addItemWithTitle:[PRLocalizer text:@"menu.export" language:self.language]
                       action:@selector(exportReports:)
                keyEquivalent:@"e"];
    [appMenu addItemWithTitle:[PRLocalizer text:@"menu.check_updates" language:self.language]
                       action:@selector(updateButtonClicked:)
                keyEquivalent:@"u"];
    [appMenu addItem:[NSMenuItem separatorItem]];
    [appMenu addItemWithTitle:[PRLocalizer text:@"menu.quit" language:self.language]
                       action:@selector(terminate:)
                keyEquivalent:@"q"];
    [appMenuItem setSubmenu:appMenu];
}

- (NSColor *)colorForStatus:(PRCheckStatus)status {
    switch (status) {
        case PRCheckStatusPass: return [NSColor systemGreenColor];
        case PRCheckStatusNeedsHardware:
            return [NSColor colorWithName:nil dynamicProvider:^NSColor *(NSAppearance *appearance) {
                NSAppearanceName match = [appearance bestMatchFromAppearancesWithNames:@[NSAppearanceNameDarkAqua, NSAppearanceNameAqua]];
                if ([match isEqualToString:NSAppearanceNameDarkAqua]) {
                    return [NSColor colorWithSRGBRed:0.99 green:0.88 blue:0.28 alpha:1.0];
                }
                return [NSColor colorWithSRGBRed:0.70 green:0.49 blue:0.00 alpha:1.0];
            }];
        case PRCheckStatusPartial: return [NSColor systemYellowColor];
        case PRCheckStatusWarn: return [NSColor systemOrangeColor];
        case PRCheckStatusFail: return [NSColor systemRedColor];
        case PRCheckStatusRunning: return [NSColor systemBlueColor];
        case PRCheckStatusSkipped: return [NSColor secondaryLabelColor];
        case PRCheckStatusPending: return [NSColor tertiaryLabelColor];
    }
    return [NSColor secondaryLabelColor];
}

- (NSString *)targetStatusLabel:(PRTargetStatus)status {
    switch (status) {
        case PRTargetStatusReady: return [PRLocalizer text:@"target.status_ready" language:self.language];
        case PRTargetStatusRemote: return [PRLocalizer text:@"target.status_remote" language:self.language];
        case PRTargetStatusDownloading: return [PRLocalizer text:@"target.status_downloading" language:self.language];
        case PRTargetStatusCached: return [PRLocalizer text:@"target.status_cached" language:self.language];
        case PRTargetStatusNotFound: return [PRLocalizer text:@"target.status_not_found" language:self.language];
        case PRTargetStatusError: return [PRLocalizer text:@"target.status_error" language:self.language];
    }
    return @"";
}

- (void)setupLanguagePopup {
    [self.languagePopup removeAllItems];
    NSArray<NSNumber *> *langs = @[@(PRLanguageEnGB), @(PRLanguageTh)];
    for (NSNumber *num in langs) {
        PRLanguage lang = (PRLanguage)num.integerValue;
        NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:[PRLocalizer displayNameForLanguage:lang]
                                                      action:nil
                                               keyEquivalent:@""];
        item.tag = (NSInteger)lang;
        item.image = [PRLocalizer flagImageForLanguage:lang size:NSMakeSize(20, 14)];
        [self.languagePopup.menu addItem:item];
    }
    [self.languagePopup selectItemWithTag:(NSInteger)self.language];
}

- (void)setupTargetsTable {
    self.targetsTable = [[NSTableView alloc] initWithFrame:NSZeroRect];
    self.targetsTable.dataSource = self;
    self.targetsTable.delegate = self;
    self.targetsTable.rowHeight = 24.0;
    self.targetsTable.usesAlternatingRowBackgroundColors = YES;
    self.targetsTable.allowsMultipleSelection = YES;
    self.targetsTable.columnAutoresizingStyle = NSTableViewLastColumnOnlyAutoresizingStyle;

    NSTableColumn *useCol = [[NSTableColumn alloc] initWithIdentifier:@"use"];
    useCol.width = 42.0;
    useCol.minWidth = 36.0;
    useCol.maxWidth = 54.0;
    [self.targetsTable addTableColumn:useCol];

    NSTableColumn *nameCol = [[NSTableColumn alloc] initWithIdentifier:@"name"];
    nameCol.width = 360.0;
    nameCol.minWidth = 180.0;
    [self.targetsTable addTableColumn:nameCol];

    NSTableColumn *sourceCol = [[NSTableColumn alloc] initWithIdentifier:@"source"];
    sourceCol.width = 160.0;
    sourceCol.minWidth = 100.0;
    [self.targetsTable addTableColumn:sourceCol];

    NSTableColumn *statusCol = [[NSTableColumn alloc] initWithIdentifier:@"status"];
    statusCol.width = 140.0;
    statusCol.minWidth = 90.0;
    [self.targetsTable addTableColumn:statusCol];

    self.targetsScroll = [[NSScrollView alloc] initWithFrame:NSZeroRect];
    self.targetsScroll.documentView = self.targetsTable;
    self.targetsScroll.hasVerticalScroller = YES;
    self.targetsScroll.borderType = NSBezelBorder;
    self.targetsScroll.translatesAutoresizingMaskIntoConstraints = NO;
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;
    [self buildMainMenu];

    NSRect frame = NSMakeRect(0, 0, 900, 760);
    NSWindowStyleMask style = NSWindowStyleMaskTitled |
                              NSWindowStyleMaskClosable |
                              NSWindowStyleMaskMiniaturizable |
                              NSWindowStyleMaskResizable;
    self.window = [[NSWindow alloc] initWithContentRect:frame
                                              styleMask:style
                                                backing:NSBackingStoreBuffered
                                                  defer:NO];
    self.window.minSize = NSMakeSize(740, 620);
    self.window.title = [PRLocalizer text:@"app.title" language:self.language];

    __weak typeof(self) weakSelf = self;
    PRDropView *root = [[PRDropView alloc] initWithFrame:frame];
    root.onDropPaths = ^(NSArray<NSString *> *paths) {
        [weakSelf addLocalTargetPaths:paths];
    };
    self.window.contentView = root;

    NSStackView *mainStack = [NSStackView stackViewWithViews:@[]];
    mainStack.orientation = NSUserInterfaceLayoutOrientationVertical;
    mainStack.alignment = NSLayoutAttributeLeading;
    mainStack.spacing = 12;
    mainStack.edgeInsets = NSEdgeInsetsMake(20, 22, 18, 22);
    mainStack.translatesAutoresizingMaskIntoConstraints = NO;
    [root addSubview:mainStack];
    [NSLayoutConstraint activateConstraints:@[
        [mainStack.topAnchor constraintEqualToAnchor:root.topAnchor],
        [mainStack.bottomAnchor constraintEqualToAnchor:root.bottomAnchor],
        [mainStack.leadingAnchor constraintEqualToAnchor:root.leadingAnchor],
        [mainStack.trailingAnchor constraintEqualToAnchor:root.trailingAnchor],
    ]];

    // Header row with title + country-flag dropdown language selector.
    NSStackView *headerRow = [NSStackView stackViewWithViews:@[]];
    headerRow.orientation = NSUserInterfaceLayoutOrientationHorizontal;
    headerRow.alignment = NSLayoutAttributeTop;
    headerRow.spacing = 12;

    NSStackView *titleStack = [NSStackView stackViewWithViews:@[]];
    titleStack.orientation = NSUserInterfaceLayoutOrientationVertical;
    titleStack.alignment = NSLayoutAttributeLeading;
    titleStack.spacing = 4;

    self.titleLabel = [NSTextField labelWithString:@""];
    self.titleLabel.font = [NSFont boldSystemFontOfSize:20.0];
    self.subtitleLabel = [NSTextField wrappingLabelWithString:@""];
    self.subtitleLabel.font = [NSFont systemFontOfSize:13.0];
    self.subtitleLabel.textColor = [NSColor secondaryLabelColor];
    [titleStack addArrangedSubview:self.titleLabel];
    [titleStack addArrangedSubview:self.subtitleLabel];

    self.languagePopup = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:NO];
    self.languagePopup.target = self;
    self.languagePopup.action = @selector(languageChanged:);
    [self setupLanguagePopup];
    [self.languagePopup setContentHuggingPriority:NSLayoutPriorityRequired
                                   forOrientation:NSLayoutConstraintOrientationHorizontal];

    [headerRow addArrangedSubview:titleStack];
    [headerRow addArrangedSubview:self.languagePopup];
    [mainStack addArrangedSubview:headerRow];
    [headerRow.widthAnchor constraintEqualToAnchor:mainStack.widthAnchor constant:-44].active = YES;

    // Multi-target checklist card.
    NSBox *targetBox = [[NSBox alloc] init];
    targetBox.boxType = NSBoxCustom;
    targetBox.cornerRadius = 8.0;
    targetBox.borderColor = [NSColor separatorColor];
    targetBox.borderWidth = 1.0;
    targetBox.fillColor = [NSColor controlBackgroundColor];
    targetBox.translatesAutoresizingMaskIntoConstraints = NO;

    NSStackView *targetInner = [NSStackView stackViewWithViews:@[]];
    targetInner.orientation = NSUserInterfaceLayoutOrientationVertical;
    targetInner.alignment = NSLayoutAttributeLeading;
    targetInner.spacing = 6;
    targetInner.edgeInsets = NSEdgeInsetsMake(10, 12, 10, 12);
    targetInner.translatesAutoresizingMaskIntoConstraints = NO;
    [targetBox addSubview:targetInner];
    [NSLayoutConstraint activateConstraints:@[
        [targetInner.topAnchor constraintEqualToAnchor:targetBox.topAnchor],
        [targetInner.bottomAnchor constraintEqualToAnchor:targetBox.bottomAnchor],
        [targetInner.leadingAnchor constraintEqualToAnchor:targetBox.leadingAnchor],
        [targetInner.trailingAnchor constraintEqualToAnchor:targetBox.trailingAnchor],
    ]];

    NSStackView *targetHeaderRow = [NSStackView stackViewWithViews:@[]];
    targetHeaderRow.orientation = NSUserInterfaceLayoutOrientationHorizontal;
    targetHeaderRow.spacing = 8;
    self.targetLabel = [NSTextField labelWithString:@""];
    self.targetLabel.font = [NSFont boldSystemFontOfSize:12.5];
    self.targetCountLabel = [NSTextField labelWithString:@""];
    self.targetCountLabel.font = [NSFont systemFontOfSize:11.5];
    self.targetCountLabel.textColor = [NSColor secondaryLabelColor];
    self.targetSyncLabel = [NSTextField labelWithString:@""];
    self.targetSyncLabel.font = [NSFont systemFontOfSize:11.5];
    self.targetSyncLabel.textColor = [NSColor secondaryLabelColor];
    self.targetSyncLabel.lineBreakMode = NSLineBreakByTruncatingTail;
    [targetHeaderRow addArrangedSubview:self.targetLabel];
    [targetHeaderRow addArrangedSubview:self.targetCountLabel];
    [targetHeaderRow addArrangedSubview:self.targetSyncLabel];
    [targetInner addArrangedSubview:targetHeaderRow];
    [targetHeaderRow.widthAnchor constraintEqualToAnchor:targetInner.widthAnchor constant:-24].active = YES;

    [self setupTargetsTable];
    [targetInner addArrangedSubview:self.targetsScroll];
    [self.targetsScroll.widthAnchor constraintEqualToAnchor:targetInner.widthAnchor constant:-24].active = YES;
    [self.targetsScroll.heightAnchor constraintEqualToConstant:118.0].active = YES;

    NSStackView *targetButtonsRow = [NSStackView stackViewWithViews:@[]];
    targetButtonsRow.orientation = NSUserInterfaceLayoutOrientationHorizontal;
    targetButtonsRow.spacing = 8;
    self.addTargetsButton = [NSButton buttonWithTitle:@"" target:self action:@selector(chooseTarget:)];
    self.removeTargetsButton = [NSButton buttonWithTitle:@"" target:self action:@selector(removeSelectedTargets:)];
    self.selectAllTargetsButton = [NSButton buttonWithTitle:@"" target:self action:@selector(selectAllTargets:)];
    self.clearTargetsButton = [NSButton buttonWithTitle:@"" target:self action:@selector(clearTarget:)];
    self.syncReleasesButton = [NSButton buttonWithTitle:@"" target:self action:@selector(syncReleasesClicked:)];
    [targetButtonsRow addArrangedSubview:self.addTargetsButton];
    [targetButtonsRow addArrangedSubview:self.removeTargetsButton];
    [targetButtonsRow addArrangedSubview:self.selectAllTargetsButton];
    [targetButtonsRow addArrangedSubview:self.clearTargetsButton];
    [targetButtonsRow addArrangedSubview:self.syncReleasesButton];
    [targetInner addArrangedSubview:targetButtonsRow];
    [targetButtonsRow.widthAnchor constraintEqualToAnchor:targetInner.widthAnchor constant:-24].active = YES;

    self.dropHintLabel = [NSTextField wrappingLabelWithString:@""];
    self.dropHintLabel.font = [NSFont systemFontOfSize:11.5];
    self.dropHintLabel.textColor = [NSColor tertiaryLabelColor];
    [targetInner addArrangedSubview:self.dropHintLabel];

    self.quarantineCheckbox = [NSButton checkboxWithTitle:@"" target:self action:@selector(quarantineToggled:)];
    self.quarantineCheckbox.state = self.runQuarantineProbe ? NSControlStateValueOn : NSControlStateValueOff;
    [targetInner addArrangedSubview:self.quarantineCheckbox];

    [mainStack addArrangedSubview:targetBox];
    [targetBox.widthAnchor constraintEqualToAnchor:mainStack.widthAnchor constant:-44].active = YES;

    // Action bar.
    NSStackView *actionRow = [NSStackView stackViewWithViews:@[]];
    actionRow.orientation = NSUserInterfaceLayoutOrientationHorizontal;
    actionRow.spacing = 10;
    self.runButton = [NSButton buttonWithTitle:@"" target:self action:@selector(runAllChecks:)];
    self.runButton.bezelStyle = NSBezelStyleRounded;
    self.runButton.keyEquivalent = @"\r";
    self.runSpinner = [[NSProgressIndicator alloc] init];
    self.runSpinner.style = NSProgressIndicatorStyleSpinning;
    self.runSpinner.controlSize = NSControlSizeSmall;
    self.runSpinner.indeterminate = YES;
    self.runSpinner.displayedWhenStopped = NO;
    [self.runSpinner setContentHuggingPriority:NSLayoutPriorityRequired
                                forOrientation:NSLayoutConstraintOrientationHorizontal];
    self.jsonCopyButton = [NSButton buttonWithTitle:@"" target:self action:@selector(copyReportJSON:)];
    self.exportButton = [NSButton buttonWithTitle:@"" target:self action:@selector(exportReports:)];
    self.summaryLabel = [NSTextField wrappingLabelWithString:@""];
    self.summaryLabel.font = [NSFont systemFontOfSize:12.5];
    self.summaryLabel.textColor = [NSColor secondaryLabelColor];
    [actionRow addArrangedSubview:self.runButton];
    [actionRow addArrangedSubview:self.runSpinner];
    [actionRow addArrangedSubview:self.jsonCopyButton];
    [actionRow addArrangedSubview:self.exportButton];
    [actionRow addArrangedSubview:self.summaryLabel];
    [mainStack addArrangedSubview:actionRow];
    [actionRow.widthAnchor constraintEqualToAnchor:mainStack.widthAnchor constant:-44].active = YES;

    // Scrollable check cards.
    self.checksScroll = [[NSScrollView alloc] init];
    self.checksScroll.hasVerticalScroller = YES;
    self.checksScroll.borderType = NSBezelBorder;
    self.checksScroll.translatesAutoresizingMaskIntoConstraints = NO;

    self.checksStack = [NSStackView stackViewWithViews:@[]];
    self.checksStack.orientation = NSUserInterfaceLayoutOrientationVertical;
    self.checksStack.alignment = NSLayoutAttributeLeading;
    self.checksStack.spacing = 8;
    self.checksStack.edgeInsets = NSEdgeInsetsMake(10, 10, 10, 10);
    self.checksStack.translatesAutoresizingMaskIntoConstraints = NO;

    NSView *docView = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 820, 380)];
    docView.translatesAutoresizingMaskIntoConstraints = NO;
    [docView addSubview:self.checksStack];
    self.checksScroll.documentView = docView;

    [NSLayoutConstraint activateConstraints:@[
        [self.checksStack.topAnchor constraintEqualToAnchor:docView.topAnchor],
        [self.checksStack.bottomAnchor constraintEqualToAnchor:docView.bottomAnchor],
        [self.checksStack.leadingAnchor constraintEqualToAnchor:docView.leadingAnchor],
        [self.checksStack.trailingAnchor constraintEqualToAnchor:docView.trailingAnchor],
        [docView.widthAnchor constraintEqualToAnchor:self.checksScroll.contentView.widthAnchor],
    ]];

    [mainStack addArrangedSubview:self.checksScroll];
    [self.checksScroll.widthAnchor constraintEqualToAnchor:mainStack.widthAnchor constant:-44].active = YES;
    [self.checksScroll.heightAnchor constraintGreaterThanOrEqualToConstant:260].active = YES;

    // Footer row with dynamic Bundle.main version and self-update controls.
    NSStackView *footerRow = [NSStackView stackViewWithViews:@[]];
    footerRow.orientation = NSUserInterfaceLayoutOrientationHorizontal;
    footerRow.alignment = NSLayoutAttributeCenterY;
    footerRow.spacing = 10;

    self.versionLabel = [NSTextField labelWithString:@""];
    self.versionLabel.font = [NSFont monospacedSystemFontOfSize:11.0 weight:NSFontWeightRegular];
    self.versionLabel.textColor = [NSColor secondaryLabelColor];
    [self.versionLabel setContentHuggingPriority:NSLayoutPriorityRequired
                                  forOrientation:NSLayoutConstraintOrientationHorizontal];

    self.updateStatusLabel = [NSTextField labelWithString:@""];
    self.updateStatusLabel.font = [NSFont systemFontOfSize:11.5];
    self.updateStatusLabel.textColor = [NSColor secondaryLabelColor];
    self.updateStatusLabel.lineBreakMode = NSLineBreakByTruncatingTail;

    self.updateButton = [NSButton buttonWithTitle:@"" target:self action:@selector(updateButtonClicked:)];
    self.updateButton.bezelStyle = NSBezelStyleRounded;
    [self.updateButton setContentHuggingPriority:NSLayoutPriorityRequired
                                  forOrientation:NSLayoutConstraintOrientationHorizontal];

    [footerRow addArrangedSubview:self.versionLabel];
    [footerRow addArrangedSubview:self.updateStatusLabel];
    [footerRow addArrangedSubview:self.updateButton];
    [mainStack addArrangedSubview:footerRow];
    [footerRow.widthAnchor constraintEqualToAnchor:mainStack.widthAnchor constant:-44].active = YES;

    [self applyLocalization];
    [self.window center];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];

    // B5: seed CLI --target into targetItems before starting release catalog sync.
    if (self.targetPath.length > 0) {
        [self addLocalTargetPaths:@[self.targetPath]];
    }

    // Non-blocking auto-discovery of baked-in GitHub Releases targets on launch.
    [self syncReleasesClicked:nil];

    // Non-blocking launch-time check for app updates so users see newer versions immediately.
    [self startUpdateCheck];
}

#pragma mark - NSTableViewDataSource / NSTableViewDelegate

- (NSInteger)numberOfRowsInTableView:(NSTableView *)tableView {
    (void)tableView;
    return (NSInteger)self.targetItems.count;
}

- (nullable NSView *)tableView:(NSTableView *)tableView
            viewForTableColumn:(nullable NSTableColumn *)tableColumn
                           row:(NSInteger)row {
    if (row < 0 || row >= (NSInteger)self.targetItems.count) return nil;
    PRTargetItem *item = self.targetItems[(NSUInteger)row];
    NSString *ident = tableColumn.identifier ?: @"";

    if ([ident isEqualToString:@"use"]) {
        NSButton *cb = [tableView makeViewWithIdentifier:@"useCell" owner:self];
        if (!cb) {
            cb = [NSButton checkboxWithTitle:@"" target:self action:@selector(targetRowCheckboxToggled:)];
            cb.identifier = @"useCell";
        }
        cb.tag = row;
        cb.state = item.selected ? NSControlStateValueOn : NSControlStateValueOff;
        cb.enabled = !self.isRunning;
        return cb;
    }

    NSTextField *tf = [tableView makeViewWithIdentifier:ident owner:self];
    if (!tf) {
        tf = [NSTextField labelWithString:@""];
        tf.identifier = ident;
        tf.font = [NSFont systemFontOfSize:11.5];
        tf.lineBreakMode = NSLineBreakByTruncatingMiddle;
    }

    if ([ident isEqualToString:@"name"]) {
        tf.stringValue = item.displayName ?: @"";
        tf.toolTip = item.localPath ?: item.downloadURL.absoluteString ?: item.displayName;
        tf.textColor = [NSColor labelColor];
    } else if ([ident isEqualToString:@"source"]) {
        NSString *srcLabel = (item.source == PRTargetSourceGitHubRelease)
            ? [PRLocalizer text:@"target.source_github" language:self.language]
            : [PRLocalizer text:@"target.source_local" language:self.language];
        tf.stringValue = [NSString stringWithFormat:@".%@ · %@", item.kind ?: @"?", srcLabel];
        tf.textColor = [NSColor secondaryLabelColor];
    } else if ([ident isEqualToString:@"status"]) {
        tf.stringValue = [self targetStatusLabel:item.status];
        if (item.status == PRTargetStatusError) {
            tf.textColor = [NSColor systemRedColor];
            tf.toolTip = item.errorMessage;
        } else if (item.status == PRTargetStatusCached || item.status == PRTargetStatusReady) {
            tf.textColor = [NSColor systemGreenColor];
            tf.toolTip = item.localPath;
        } else {
            tf.textColor = [NSColor secondaryLabelColor];
            tf.toolTip = nil;
        }
    }
    return tf;
}

- (void)tableViewSelectionDidChange:(NSNotification *)notification {
    (void)notification;
    self.removeTargetsButton.enabled = (self.targetsTable.selectedRowIndexes.count > 0 && !self.isRunning);
}

- (void)targetRowCheckboxToggled:(NSButton *)sender {
    NSInteger row = sender.tag;
    if (row >= 0 && row < (NSInteger)self.targetItems.count) {
        self.targetItems[(NSUInteger)row].selected = (sender.state == NSControlStateValueOn);
        [self syncLegacyTargetPath];
        [self updateTargetControlsLocalization];
    }
}

#pragma mark - Localization

- (void)updateTargetControlsLocalization {
    self.targetLabel.stringValue = [PRLocalizer text:@"target.title" language:self.language];
    NSUInteger selCount = [self selectedTargetCount];
    if (self.targetItems.count == 0) {
        self.targetCountLabel.stringValue = [PRLocalizer text:@"target.self" language:self.language];
    } else {
        NSString *fmt = [PRLocalizer text:@"target.count_format" language:self.language];
        self.targetCountLabel.stringValue = [NSString stringWithFormat:fmt, (unsigned long)selCount];
    }
    self.targetSyncLabel.stringValue = self.releaseSyncStatusText ?: @"";

    NSTableColumn *useCol = [self.targetsTable tableColumnWithIdentifier:@"use"];
    NSTableColumn *nameCol = [self.targetsTable tableColumnWithIdentifier:@"name"];
    NSTableColumn *sourceCol = [self.targetsTable tableColumnWithIdentifier:@"source"];
    NSTableColumn *statusCol = [self.targetsTable tableColumnWithIdentifier:@"status"];
    useCol.title = [PRLocalizer text:@"target.col_use" language:self.language];
    nameCol.title = [PRLocalizer text:@"target.col_name" language:self.language];
    sourceCol.title = [PRLocalizer text:@"target.col_source" language:self.language];
    statusCol.title = [PRLocalizer text:@"target.col_status" language:self.language];

    self.addTargetsButton.title = [PRLocalizer text:@"target.choose" language:self.language];
    self.addTargetsButton.enabled = !self.isRunning;
    self.removeTargetsButton.title = [PRLocalizer text:@"target.remove" language:self.language];
    self.removeTargetsButton.enabled = (self.targetsTable.selectedRowIndexes.count > 0 && !self.isRunning);
    self.selectAllTargetsButton.title = [PRLocalizer text:@"target.select_all" language:self.language];
    self.selectAllTargetsButton.enabled = (self.targetItems.count > 0 && !self.isRunning);
    self.clearTargetsButton.title = [PRLocalizer text:@"target.clear" language:self.language];
    self.clearTargetsButton.enabled = (selCount > 0 && !self.isRunning);
    self.syncReleasesButton.title = self.isSyncingReleases
        ? [PRLocalizer text:@"target.syncing" language:self.language]
        : [PRLocalizer text:@"target.sync_releases" language:self.language];
    self.syncReleasesButton.enabled = (!self.isSyncingReleases && !self.isRunning);
}

- (void)updateRunControlsState {
    BOOL busy = (self.isRunning || self.runQueuedAfterSync);
    if (busy) {
        NSString *titleKey = self.isDownloadingTargets ? @"button.downloading" : @"button.running";
        self.runButton.title = [PRLocalizer text:titleKey language:self.language];
        self.runButton.enabled = NO;
        self.jsonCopyButton.enabled = NO;
        self.exportButton.enabled = NO;
        [self.runSpinner startAnimation:nil];
    } else {
        self.runButton.title = [PRLocalizer text:@"button.run_all" language:self.language];
        self.runButton.enabled = YES;
        self.jsonCopyButton.enabled = (self.hasCompletedRun && !self.isRunning);
        self.exportButton.enabled = (self.hasCompletedRun && !self.isRunning);
        [self.runSpinner stopAnimation:nil];
    }
}

- (void)applyLocalization {
    self.window.title = [PRLocalizer text:@"app.title" language:self.language];
    self.titleLabel.stringValue = [PRLocalizer text:@"app.title" language:self.language];
    self.subtitleLabel.stringValue = [PRLocalizer text:@"app.subtitle" language:self.language];
    self.dropHintLabel.stringValue = [PRLocalizer text:@"target.drop_hint" language:self.language];
    self.quarantineCheckbox.title = [PRLocalizer text:@"options.quarantine" language:self.language];
    self.jsonCopyButton.title = [PRLocalizer text:@"button.copy_json" language:self.language];
    self.exportButton.title = [PRLocalizer text:@"button.export" language:self.language];
    [self updateRunControlsState];
    [self updateTargetControlsLocalization];
    [self.targetsTable reloadData];
    [self updateFooterLocalization];
    if (self.runQueuedAfterSync) {
        self.activeRunStatusText = [PRLocalizer text:@"summary.waiting_sync" language:self.language];
    }
    [self updateSummaryLabel];
    [self rebuildChecksUI];
    [self buildMainMenu];
}

- (void)updateFooterLocalization {
    NSString *verFmt = [PRLocalizer text:@"update.version_format" language:self.language];
    self.versionLabel.stringValue = [NSString stringWithFormat:verFmt, [self.currentVersion displayString]];

    switch (self.updateState) {
        case PRUpdateStateIdle:
            self.updateStatusLabel.stringValue = @"";
            self.updateButton.title = [PRLocalizer text:@"update.check" language:self.language];
            self.updateButton.enabled = YES;
            break;
        case PRUpdateStateChecking:
            self.updateStatusLabel.stringValue = [PRLocalizer text:@"update.checking" language:self.language];
            self.updateButton.title = [PRLocalizer text:@"update.checking" language:self.language];
            self.updateButton.enabled = NO;
            break;
        case PRUpdateStateUpToDate: {
            NSString *fmt = [PRLocalizer text:@"update.up_to_date" language:self.language];
            self.updateStatusLabel.stringValue = [NSString stringWithFormat:fmt, [self.currentVersion displayString]];
            self.updateButton.title = [PRLocalizer text:@"update.check" language:self.language];
            self.updateButton.enabled = YES;
            break;
        }
        case PRUpdateStateUpdateAvailable: {
            NSString *newVer = self.availableUpdate ? [self.availableUpdate.version displayString] : @"";
            NSString *statusFmt = [PRLocalizer text:@"update.available" language:self.language];
            NSString *btnFmt = [PRLocalizer text:@"update.install" language:self.language];
            self.updateStatusLabel.stringValue = [NSString stringWithFormat:statusFmt, newVer];
            self.updateButton.title = [NSString stringWithFormat:btnFmt, newVer];
            self.updateButton.enabled = YES;
            break;
        }
        case PRUpdateStateDownloading: {
            NSString *fmt = [PRLocalizer text:@"update.downloading" language:self.language];
            self.updateStatusLabel.stringValue = [NSString stringWithFormat:fmt, self.updateDetailText ?: @""];
            self.updateButton.title = [PRLocalizer text:@"update.installing" language:self.language];
            self.updateButton.enabled = NO;
            break;
        }
        case PRUpdateStateInstalling:
            self.updateStatusLabel.stringValue = [PRLocalizer text:@"update.installing" language:self.language];
            self.updateButton.title = [PRLocalizer text:@"update.installing" language:self.language];
            self.updateButton.enabled = NO;
            break;
        case PRUpdateStateError: {
            NSString *fmt = [PRLocalizer text:@"update.error" language:self.language];
            self.updateStatusLabel.stringValue = [NSString stringWithFormat:fmt, self.updateDetailText ?: @"unknown"];
            self.updateButton.title = [PRLocalizer text:@"update.check" language:self.language];
            self.updateButton.enabled = YES;
            break;
        }
    }
}

- (void)startUpdateCheck {
    if (self.updateState == PRUpdateStateChecking ||
        self.updateState == PRUpdateStateDownloading ||
        self.updateState == PRUpdateStateInstalling) {
        return;
    }

    self.updateState = PRUpdateStateChecking;
    self.updateDetailText = nil;
    self.availableUpdate = nil;
    [self updateFooterLocalization];

    [PRUpdateChecker checkForUpdatesWithCurrentVersion:self.currentVersion
                                            completion:^(PRUpdateRelease *release, NSError *error) {
        if (error) {
            self.updateState = PRUpdateStateError;
            self.updateDetailText = error.localizedDescription ?: @"unknown";
        } else if (release) {
            self.availableUpdate = release;
            self.updateState = PRUpdateStateUpdateAvailable;
        } else {
            self.updateState = PRUpdateStateUpToDate;
        }
        [self updateFooterLocalization];
    }];
}

- (void)updateButtonClicked:(id)sender {
    (void)sender;
    if (self.updateState == PRUpdateStateChecking ||
        self.updateState == PRUpdateStateDownloading ||
        self.updateState == PRUpdateStateInstalling) {
        return;
    }

    if (self.updateState == PRUpdateStateUpdateAvailable && self.availableUpdate != nil) {
        self.updateState = PRUpdateStateDownloading;
        self.updateDetailText = self.availableUpdate.zipDownloadURL.lastPathComponent ?: @"";
        [self updateFooterLocalization];

        [PRUpdateChecker downloadVerifyAndInstallRelease:self.availableUpdate
                                                progress:^(PRUpdateState state, NSString *detail) {
            self.updateState = state;
            self.updateDetailText = detail;
            [self updateFooterLocalization];
        } completion:^(BOOL success, NSError *error) {
            if (!success) {
                self.updateState = PRUpdateStateError;
                self.updateDetailText = error.localizedDescription ?: @"unknown";
                [self updateFooterLocalization];
            }
        }];
        return;
    }

    [self startUpdateCheck];
}

- (void)updateSummaryLabel {
    if (self.isRunning || self.runQueuedAfterSync) {
        self.summaryLabel.stringValue = self.activeRunStatusText ?: [PRLocalizer text:@"summary.running" language:self.language];
        return;
    }
    NSUInteger passCount = 0, needsHwCount = 0, partialCount = 0, warnCount = 0, failCount = 0, skipCount = 0;
    for (PRCheckResult *r in self.results) {
        if (r.status == PRCheckStatusPass) passCount++;
        else if (r.status == PRCheckStatusNeedsHardware) needsHwCount++;
        else if (r.status == PRCheckStatusPartial) partialCount++;
        else if (r.status == PRCheckStatusWarn) warnCount++;
        else if (r.status == PRCheckStatusFail) failCount++;
        else if (r.status == PRCheckStatusSkipped) skipCount++;
    }
    if (passCount + needsHwCount + partialCount + warnCount + failCount + skipCount == 0) {
        self.summaryLabel.stringValue = [PRLocalizer text:@"summary.idle" language:self.language];
    } else {
        NSString *fmt = [PRLocalizer text:@"summary.format" language:self.language];
        self.summaryLabel.stringValue = [NSString stringWithFormat:fmt,
                                         (unsigned long)passCount,
                                         (unsigned long)needsHwCount,
                                         (unsigned long)partialCount,
                                         (unsigned long)warnCount,
                                         (unsigned long)failCount,
                                         (unsigned long)skipCount];
    }
}

- (void)rebuildChecksUI {
    for (NSView *view in [self.checksStack.arrangedSubviews copy]) {
        [self.checksStack removeArrangedSubview:view];
        [view removeFromSuperview];
    }

    for (NSUInteger idx = 0; idx < self.results.count; idx++) {
        PRCheckResult *r = self.results[idx];
        NSBox *card = [[NSBox alloc] init];
        card.boxType = NSBoxCustom;
        card.cornerRadius = 7.0;
        card.borderWidth = 1.0;
        card.borderColor = [NSColor separatorColor];
        card.fillColor = [NSColor controlBackgroundColor];
        card.translatesAutoresizingMaskIntoConstraints = NO;

        NSStackView *inner = [NSStackView stackViewWithViews:@[]];
        inner.orientation = NSUserInterfaceLayoutOrientationVertical;
        inner.alignment = NSLayoutAttributeLeading;
        inner.spacing = 6;
        inner.edgeInsets = NSEdgeInsetsMake(10, 12, 10, 12);
        inner.translatesAutoresizingMaskIntoConstraints = NO;
        [card addSubview:inner];
        [NSLayoutConstraint activateConstraints:@[
            [inner.topAnchor constraintEqualToAnchor:card.topAnchor],
            [inner.bottomAnchor constraintEqualToAnchor:card.bottomAnchor],
            [inner.leadingAnchor constraintEqualToAnchor:card.leadingAnchor],
            [inner.trailingAnchor constraintEqualToAnchor:card.trailingAnchor],
        ]];

        NSStackView *top = [NSStackView stackViewWithViews:@[]];
        top.orientation = NSUserInterfaceLayoutOrientationHorizontal;
        top.spacing = 10;

        NSTextField *title = [NSTextField labelWithString:[PRLocalizer text:r.titleKey language:self.language]];
        title.font = [NSFont boldSystemFontOfSize:13.0];

        NSTextField *badge = [NSTextField labelWithString:[PRLocalizer statusLabel:r.status language:self.language]];
        badge.font = [NSFont boldSystemFontOfSize:12.0];
        badge.textColor = [self colorForStatus:r.status];
        [badge setContentHuggingPriority:NSLayoutPriorityRequired forOrientation:NSLayoutConstraintOrientationHorizontal];

        NSButton *toggle = [NSButton buttonWithTitle:[PRLocalizer text:(r.expanded ? @"button.hide_details" : @"button.show_details")
                                                              language:self.language]
                                              target:self
                                              action:@selector(toggleDetails:)];
        toggle.tag = (NSInteger)idx;
        toggle.bezelStyle = NSBezelStyleInline;

        [top addArrangedSubview:title];
        [top addArrangedSubview:badge];
        [top addArrangedSubview:toggle];
        [inner addArrangedSubview:top];
        [top.widthAnchor constraintEqualToAnchor:inner.widthAnchor constant:-24].active = YES;

        NSTextField *summary = [NSTextField wrappingLabelWithString:
                                (r.summaryDetail ?: [PRLocalizer text:r.summaryKey language:self.language])];
        summary.font = [NSFont systemFontOfSize:12.0];
        summary.textColor = [NSColor secondaryLabelColor];
        [inner addArrangedSubview:summary];

        if (r.expanded) {
            NSString *timingLine = (r.durationMs > 0.0)
                ? [NSString stringWithFormat:@"duration_ms: %.1f\n\n", r.durationMs]
                : @"";
            NSString *diagText = [NSString stringWithFormat:@"%@%@", timingLine, (r.diagnostics.length > 0 ? r.diagnostics : @"—")];
            NSTextField *diag = [NSTextField wrappingLabelWithString:diagText];
            diag.font = [NSFont monospacedSystemFontOfSize:11.0 weight:NSFontWeightRegular];
            diag.selectable = YES;
            [inner addArrangedSubview:diag];
        }

        [self.checksStack addArrangedSubview:card];
        [card.widthAnchor constraintEqualToAnchor:self.checksStack.widthAnchor constant:-20].active = YES;
    }
}

#pragma mark - Actions

- (void)languageChanged:(id)sender {
    (void)sender;
    NSInteger tag = self.languagePopup.selectedTag;
    self.language = (tag == (NSInteger)PRLanguageTh) ? PRLanguageTh : PRLanguageEnGB;
    [self applyLocalization];
}

- (void)quarantineToggled:(id)sender {
    (void)sender;
    self.runQuarantineProbe = (self.quarantineCheckbox.state == NSControlStateValueOn);
}

- (void)chooseTarget:(id)sender {
    (void)sender;
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.canChooseFiles = YES;
    panel.canChooseDirectories = NO;
    panel.allowsMultipleSelection = YES;
    panel.treatsFilePackagesAsDirectories = NO;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result) {
        if (result == NSModalResponseOK && panel.URLs.count > 0) {
            NSMutableArray<NSString *> *paths = [NSMutableArray array];
            for (NSURL *u in panel.URLs) {
                if (u.path.length > 0) [paths addObject:u.path];
            }
            [self addLocalTargetPaths:paths];
        }
    }];
}

- (void)removeSelectedTargets:(id)sender {
    (void)sender;
    NSIndexSet *rows = self.targetsTable.selectedRowIndexes;
    if (rows.count == 0) return;
    [self.targetItems removeObjectsAtIndexes:rows];
    [self syncLegacyTargetPath];
    [self.targetsTable reloadData];
    [self updateTargetControlsLocalization];
}

- (void)selectAllTargets:(id)sender {
    (void)sender;
    for (PRTargetItem *item in self.targetItems) {
        item.selected = YES;
    }
    [self syncLegacyTargetPath];
    [self.targetsTable reloadData];
    [self updateTargetControlsLocalization];
}

- (void)clearTarget:(id)sender {
    (void)sender;
    for (PRTargetItem *item in self.targetItems) {
        item.selected = NO;
    }
    [self syncLegacyTargetPath];
    [self.targetsTable reloadData];
    [self updateTargetControlsLocalization];
}

- (void)syncReleasesClicked:(id)sender {
    (void)sender;
    if (self.isSyncingReleases) return;
    self.isSyncingReleases = YES;
    self.releaseSyncStatusText = [PRLocalizer text:@"target.syncing" language:self.language];
    [self updateTargetControlsLocalization];

    [PRReleaseTargetsManager syncReleaseTargetsWithCompletion:^(NSArray<PRTargetItem *> *items, NSError *error) {
        self.isSyncingReleases = NO;
        if (error) {
            NSString *fmt = [PRLocalizer text:@"target.sync_failed" language:self.language];
            self.releaseSyncStatusText = [NSString stringWithFormat:fmt, error.localizedDescription ?: @"unknown"];
        } else {
            [self mergeRemoteTargetItems:items];
            NSString *fmt = [PRLocalizer text:@"target.sync_done" language:self.language];
            self.releaseSyncStatusText = [NSString stringWithFormat:fmt, (unsigned long)items.count];
        }
        [self updateTargetControlsLocalization];
        if (self.runQueuedAfterSync) {
            self.runQueuedAfterSync = NO;
            [self runAllChecks:nil];
        }
    }];
}

- (void)toggleDetails:(NSButton *)sender {
    NSInteger idx = sender.tag;
    if (idx >= 0 && idx < (NSInteger)self.results.count) {
        self.results[(NSUInteger)idx].expanded = !self.results[(NSUInteger)idx].expanded;
        [self rebuildChecksUI];
    }
}

- (void)runChecksWithSelectedTargets:(NSArray<NSString *> *)targets
                   failedRemoteItems:(NSArray<PRTargetItem *> *)failedRemoteItems {
    NSDictionary *windowInfo = @{
        @"hasWindow": @(self.window != nil),
        @"scaleFactor": @(self.window ? self.window.backingScaleFactor : 1.0),
        @"screenDescription": self.window.screen.localizedName ?: @"Default Display",
    };

    // N6: snapshot the exact target paths used for this run so reports match what was executed.
    self.lastRunTargetPaths = [targets copy];

    NSMutableDictionary<NSString *, NSNumber *> *expandedByID = [NSMutableDictionary dictionary];
    for (PRCheckResult *existing in self.results) {
        if (existing.checkID.length > 0) {
            expandedByID[existing.checkID] = @(existing.expanded);
        }
    }

    NSMutableArray<PRCheckResult *> *freshResults = [[PRRunner defaultChecks] mutableCopy];
    for (PRCheckResult *r in freshResults) {
        NSNumber *wasExpanded = expandedByID[r.checkID];
        if (wasExpanded) r.expanded = wasExpanded.boolValue;
        r.status = PRCheckStatusRunning;
    }

    // B4: record every failed download/verification target as an explicit PRCheckStatusFail result.
    for (PRTargetItem *failedItem in failedRemoteItems) {
        NSString *tid = failedItem.targetID.length > 0 ? failedItem.targetID : (failedItem.assetName ?: @"unknown");
        NSString *cid = [NSString stringWithFormat:@"release_target_download_%@", tid];
        PRCheckResult *failResult = [[PRCheckResult alloc] initWithID:cid
                                                             titleKey:@"target.source_github"
                                                           summaryKey:@"target.status_error"];
        failResult.status = PRCheckStatusFail;
        NSString *label = failedItem.displayName.length > 0 ? failedItem.displayName : tid;
        NSString *urlOrAsset = failedItem.downloadURL.absoluteString ?: (failedItem.assetName ?: @"");
        NSString *errText = failedItem.errorMessage.length > 0 ? failedItem.errorMessage : @"Download or SHA-256 verification failed";
        failResult.summaryDetail = [NSString stringWithFormat:@"%@ (%@)", label, failedItem.assetName ?: @""];
        failResult.diagnostics = [NSString stringWithFormat:@"target_id: %@\nname: %@\nasset: %@\nurl: %@\nerror: %@",
                                  tid, label, failedItem.assetName ?: @"", urlOrAsset, errText];
        failResult.metadata = @{
            @"targetID": tid,
            @"displayName": label,
            @"assetName": failedItem.assetName ?: @"",
            @"downloadURL": urlOrAsset,
            @"error": errText,
        };
        NSNumber *wasExpanded = expandedByID[cid];
        if (wasExpanded) failResult.expanded = wasExpanded.boolValue;
        [freshResults addObject:failResult];
    }

    self.results = freshResults;
    NSArray<PRCheckResult *> *snapshot = [self.results copy];
    NSUInteger runnableCount = [PRRunner defaultChecks].count;
    BOOL qProbe = self.runQuarantineProbe;
    PRLanguage lang = self.language;

    self.isDownloadingTargets = NO;
    if (runnableCount > 0 && snapshot.count > 0) {
        NSString *progFmt = [PRLocalizer text:@"summary.running_progress" language:lang];
        self.activeRunStatusText = [NSString stringWithFormat:progFmt,
                                    1UL,
                                    (unsigned long)runnableCount,
                                    [PRLocalizer text:snapshot[0].titleKey language:lang]];
    } else {
        self.activeRunStatusText = [PRLocalizer text:@"summary.running" language:lang];
    }

    [self applyLocalization];

    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSDictionary<NSString *, id> *hostMeta = [PRRunner collectHostMetadata];
        NSMutableDictionary<NSString *, id> *runInfo = [windowInfo mutableCopy];
        for (NSUInteger idx = 0; idx < runnableCount && idx < snapshot.count; idx++) {
            NSString *cid = snapshot[idx].checkID;
            PRCheckResult *updated = [PRRunner runCheckWithID:cid
                                                  targetPaths:targets
                                           runQuarantineProbe:qProbe
                                                     language:lang
                                                   windowInfo:runInfo];
            if ([cid isEqualToString:@"xcode_resource_oracles"] &&
                [updated.metadata[@"oracles"] isKindOfClass:[NSArray class]]) {
                runInfo[@"oracleResults"] = updated.metadata[@"oracles"];
            }
            NSString *nextStatus = nil;
            if (idx + 1 < runnableCount && idx + 1 < snapshot.count) {
                NSString *progFmt = [PRLocalizer text:@"summary.running_progress" language:lang];
                nextStatus = [NSString stringWithFormat:progFmt,
                              (unsigned long)(idx + 2),
                              (unsigned long)runnableCount,
                              [PRLocalizer text:snapshot[idx + 1].titleKey language:lang]];
            }
            dispatch_async(dispatch_get_main_queue(), ^{
                if (idx < self.results.count) {
                    updated.expanded = self.results[idx].expanded;
                    self.results[idx] = updated;
                }
                if (nextStatus) {
                    self.activeRunStatusText = nextStatus;
                }
                [self rebuildChecksUI];
                [self updateSummaryLabel];
            });
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            self.cachedHostMetadata = hostMeta;
            self.hasCompletedRun = YES;
            self.isRunning = NO;
            self.isDownloadingTargets = NO;
            self.activeRunStatusText = nil;
            [self applyLocalization];
        });
    });
}

- (void)runAllChecks:(id)sender {
    (void)sender;
    if (self.isRunning) return;
    if (self.isSyncingReleases) {
        self.runQueuedAfterSync = YES;
        self.activeRunStatusText = [PRLocalizer text:@"summary.waiting_sync" language:self.language];
        [self updateRunControlsState];
        [self updateTargetControlsLocalization];
        [self updateSummaryLabel];
        return;
    }
    self.isRunning = YES;
    self.isDownloadingTargets = YES;
    self.activeRunStatusText = [PRLocalizer text:@"summary.downloading_targets" language:self.language];
    [self updateRunControlsState];
    [self updateTargetControlsLocalization];
    [self updateSummaryLabel];

    // N6: snapshot selected target items at the start of Run All so a mid-run catalog sync cannot mutate them.
    NSArray<PRTargetItem *> *itemsSnapshot = [self.targetItems copy];
    [PRReleaseTargetsManager ensureSelectedRemoteTargetsDownloaded:itemsSnapshot
                                                          progress:^(NSString *detail) {
        NSString *fmt = [PRLocalizer text:@"target.downloading" language:self.language];
        self.releaseSyncStatusText = [NSString stringWithFormat:fmt, detail ?: @""];
        self.activeRunStatusText = [NSString stringWithFormat:fmt, detail ?: @""];
        [self updateTargetControlsLocalization];
        [self updateSummaryLabel];
        [self.targetsTable reloadData];
    } completion:^(NSArray<PRTargetItem *> *failedItems, NSError *firstError) {
        self.isDownloadingTargets = NO;
        if (failedItems.count > 0) {
            NSString *fmt = [PRLocalizer text:@"target.sync_failed" language:self.language];
            self.releaseSyncStatusText = [NSString stringWithFormat:fmt, firstError.localizedDescription ?: @"download error"];
        }
        NSMutableArray<NSString *> *runTargets = [NSMutableArray array];
        NSSet<PRTargetItem *> *failedSet = [NSSet setWithArray:failedItems];
        for (PRTargetItem *item in itemsSnapshot) {
            if (!item.selected || [failedSet containsObject:item]) continue;
            if (item.localPath.length > 0 && ![runTargets containsObject:item.localPath]) {
                [runTargets addObject:item.localPath];
            }
        }
        [self syncLegacyTargetPath];
        [self.targetsTable reloadData];
        [self runChecksWithSelectedTargets:runTargets failedRemoteItems:failedItems];
    }];
}

- (void)copyReportJSON:(id)sender {
    (void)sender;
    if (!self.hasCompletedRun || self.isRunning) return;
    NSDictionary *report = [PRRunner buildReportDictionary:self.results
                                                  language:self.language
                                               targetPaths:self.lastRunTargetPaths
                                              hostMetadata:(self.cachedHostMetadata ?: @{})];
    NSError *error = nil;
    NSData *jsonData = [NSJSONSerialization dataWithJSONObject:report
                                                       options:NSJSONWritingPrettyPrinted | NSJSONWritingSortedKeys
                                                         error:&error];
    if (!jsonData) {
        self.summaryLabel.stringValue = [NSString stringWithFormat:
                                         [PRLocalizer text:@"export.failed" language:self.language],
                                         error.localizedDescription ?: @"unknown"];
        return;
    }
    NSString *jsonString = [[NSString alloc] initWithData:jsonData encoding:NSUTF8StringEncoding];
    NSPasteboard *pb = [NSPasteboard generalPasteboard];
    [pb clearContents];
    [pb setString:(jsonString ?: @"{}") forType:NSPasteboardTypeString];
    self.summaryLabel.stringValue = [PRLocalizer text:@"copy.success" language:self.language];
}

- (void)exportReports:(id)sender {
    (void)sender;
    if (!self.hasCompletedRun || self.isRunning) return;
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.canChooseDirectories = YES;
    panel.canChooseFiles = NO;
    panel.canCreateDirectories = YES;
    panel.title = [PRLocalizer text:@"export.title" language:self.language];
    panel.message = [PRLocalizer text:@"export.message" language:self.language];
    NSString *desktop = [NSSearchPathForDirectoriesInDomains(NSDesktopDirectory, NSUserDomainMask, YES) firstObject];
    if (desktop) {
        panel.directoryURL = [NSURL fileURLWithPath:desktop];
    }

    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse response) {
        if (response != NSModalResponseOK || !panel.URL.path) return;
        NSMutableArray<NSString *> *written = [NSMutableArray array];
        NSError *error = nil;
        BOOL ok = [PRRunner writeReportFromResults:self.results
                                          language:self.language
                                       targetPaths:self.lastRunTargetPaths
                                      hostMetadata:(self.cachedHostMetadata ?: @{})
                                       toDirectory:panel.URL.path
                                      writtenPaths:written
                                             error:&error];
        if (ok) {
            self.summaryLabel.stringValue = [NSString stringWithFormat:
                                             [PRLocalizer text:@"export.success" language:self.language],
                                             panel.URL.path];
        } else {
            self.summaryLabel.stringValue = [NSString stringWithFormat:
                                             [PRLocalizer text:@"export.failed" language:self.language],
                                             error.localizedDescription ?: @"unknown"];
        }
    }];
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {
    (void)sender;
    return YES;
}

@end
