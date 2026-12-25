import WatchKit

// 3.INIX-567: the controller class of every scene in WatchApp/Base.lproj/Interface.storyboard (the shape of the corpus watchOS storyboard).
class InterfaceController: WKInterfaceController {
    @IBOutlet weak var interfaceImage: WKInterfaceImage!
}
