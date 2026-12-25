import AppleMacrosFixture
import Foundation
import SwiftData

// Never run: the fixture only has to compile and link for Apple targets.
let container = try makeContainer()
let trip = Trip(name: "t")
print(trip.name, tripsNamed("t"), increment, resourceBundle, SyncTip().title, PlaceEntity(id: "p").name, container)

// 3.INIX-097: touch the schema types so the macro-generated conformances are linked in.
if #available(iOS 27, macOS 27, *) {
    print(OpenPhotoIntent().target.id, DeletePhotosIntent().entities.count, SendDraftIntent().target.id, RenameFileIntent().newName,
          OpenFileIntent().target.id, SearchInAppIntent().criteria, MailAccountEntity(id: "m").emailAddress, DelegateIntent())
}
