package scntool

import (
	"bytes"
	"encoding/xml"
	"fmt"
	"io"
	"strings"
)

const colladaNamespace = "http://www.collada.org/2005/11/COLLADASchema"

// UpAxis identifies the COLLADA scene up axis.
type UpAxis string

const (
	UpAxisY UpAxis = "Y_UP"
	UpAxisZ UpAxis = "Z_UP"
	UpAxisX UpAxis = "X_UP"
)

// VisualScene represents a parsed COLLADA <visual_scene>.
type VisualScene struct {
	ID   string
	Name string
}

// Scene represents the validated AST of a COLLADA document.
type Scene struct {
	Version      string
	UpAxis       UpAxis
	VisualScenes map[string]VisualScene
	ActiveScene  string
}

// ParseCOLLADA strictly parses and validates COLLADA XML using encoding/xml.
// It rejects malformed XML, non-COLLADA root elements, invalid up_axis values,
// broken scene references, and ANY unsupported non-empty scene elements
// (including prefixed/namespaced elements such as <c:node>).
func ParseCOLLADA(data []byte) (*Scene, error) {
	if len(bytes.TrimSpace(data)) == 0 {
		return nil, fmt.Errorf("collada: empty input")
	}
	dec := xml.NewDecoder(bytes.NewReader(data))
	dec.Strict = true

	var root *xml.StartElement
	for {
		tok, err := dec.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, fmt.Errorf("collada: malformed XML: %w", err)
		}
		switch t := tok.(type) {
		case xml.StartElement:
			cp := t
			root = &cp
		case xml.ProcInst, xml.Comment:
			continue
		case xml.CharData:
			if len(bytes.TrimSpace(t)) > 0 {
				return nil, fmt.Errorf("collada: unexpected character data before root element")
			}
		default:
			return nil, fmt.Errorf("collada: unexpected XML token before root element: %T", tok)
		}
		if root != nil {
			break
		}
	}
	if root == nil {
		return nil, fmt.Errorf("collada: missing root element")
	}
	if root.Name.Local != "COLLADA" {
		return nil, fmt.Errorf("collada: unsupported root element <%s>, expected <COLLADA>", formatXMLName(root.Name))
	}
	if root.Name.Space != "" && root.Name.Space != colladaNamespace {
		return nil, fmt.Errorf("collada: unsupported root namespace %q, expected %q", root.Name.Space, colladaNamespace)
	}

	scene := &Scene{
		UpAxis:       UpAxisY,
		VisualScenes: make(map[string]VisualScene),
	}
	for _, attr := range root.Attr {
		if attr.Name.Space == "" && attr.Name.Local == "version" {
			scene.Version = strings.TrimSpace(attr.Value)
		}
	}

	var stack []xml.Name
	stack = append(stack, root.Name)
	var currentVisualScene *VisualScene
	var collectingUpAxis bool
	var upAxisBuf strings.Builder

	for {
		tok, err := dec.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, fmt.Errorf("collada: malformed XML: %w", err)
		}

		switch t := tok.(type) {
		case xml.StartElement:
			if len(stack) == 0 {
				return nil, fmt.Errorf("collada: unexpected trailing element <%s> after root </COLLADA>", formatXMLName(t.Name))
			}
			parent := stack[len(stack)-1]
			depth := len(stack) // 1 = direct child of <COLLADA>

			// Enforce COLLADA namespace on every element when a default namespace is used.
			if t.Name.Space != "" && t.Name.Space != colladaNamespace {
				return nil, fmt.Errorf("collada: unsupported namespaced element <%s> (namespace %q)", formatXMLName(t.Name), t.Name.Space)
			}

			switch depth {
			case 1:
				switch t.Name.Local {
				case "asset", "library_visual_scenes", "scene":
				default:
					return nil, fmt.Errorf("collada: unsupported top-level element <%s>", formatXMLName(t.Name))
				}
			case 2:
				switch parent.Local {
				case "asset":
					if t.Name.Local == "up_axis" {
						collectingUpAxis = true
						upAxisBuf.Reset()
					} else if err := checkUnsupportedAssetChild(t.Name); err != nil {
						return nil, err
					}
				case "library_visual_scenes":
					if t.Name.Local != "visual_scene" {
						return nil, fmt.Errorf("collada: unsupported element <%s> inside <library_visual_scenes>", formatXMLName(t.Name))
					}
					vs := VisualScene{}
					for _, a := range t.Attr {
						if a.Name.Space == "" && a.Name.Local == "id" {
							vs.ID = strings.TrimSpace(a.Value)
						} else if a.Name.Space == "" && a.Name.Local == "name" {
							vs.Name = a.Value
						}
					}
					if vs.ID == "" {
						return nil, fmt.Errorf("collada: <visual_scene> missing required id attribute")
					}
					if _, dup := scene.VisualScenes[vs.ID]; dup {
						return nil, fmt.Errorf("collada: duplicate <visual_scene id=%q>", vs.ID)
					}
					scene.VisualScenes[vs.ID] = vs
					vsCopy := vs
					currentVisualScene = &vsCopy
				case "scene":
					if t.Name.Local != "instance_visual_scene" {
						return nil, fmt.Errorf("collada: unsupported element <%s> inside <scene>", formatXMLName(t.Name))
					}
					var ref string
					for _, a := range t.Attr {
						if a.Name.Space == "" && a.Name.Local == "url" {
							ref = strings.TrimSpace(a.Value)
						}
					}
					if !strings.HasPrefix(ref, "#") || len(ref) == 1 {
						return nil, fmt.Errorf("collada: <instance_visual_scene> requires local fragment url=\"#id\", got %q", ref)
					}
					if scene.ActiveScene != "" {
						return nil, fmt.Errorf("collada: multiple <instance_visual_scene> elements are not supported")
					}
					scene.ActiveScene = ref[1:]
				default:
					return nil, fmt.Errorf("collada: unsupported element <%s> inside <%s>", formatXMLName(t.Name), formatXMLName(parent))
				}
			case 3:
				if parent.Local == "visual_scene" && currentVisualScene != nil {
					return nil, fmt.Errorf("collada: unsupported scene element <%s> inside <visual_scene id=%q> (non-empty scenes are not yet supported)", formatXMLName(t.Name), currentVisualScene.ID)
				}
				return nil, fmt.Errorf("collada: unsupported element <%s> inside <%s>", formatXMLName(t.Name), formatXMLName(parent))
			default:
				return nil, fmt.Errorf("collada: unsupported nested element <%s>", formatXMLName(t.Name))
			}

			stack = append(stack, t.Name)

		case xml.CharData:
			if collectingUpAxis {
				upAxisBuf.Write(t)
			} else if len(bytes.TrimSpace(t)) > 0 {
				if len(stack) == 0 {
					return nil, fmt.Errorf("collada: unexpected trailing character data after root </COLLADA>")
				}
				parent := stack[len(stack)-1]
				return nil, fmt.Errorf("collada: unexpected character data inside <%s>", formatXMLName(parent))
			}

		case xml.EndElement:
			if len(stack) == 0 {
				return nil, fmt.Errorf("collada: unexpected closing tag </%s>", formatXMLName(t.Name))
			}
			top := stack[len(stack)-1]
			if top != t.Name {
				return nil, fmt.Errorf("collada: mismatched closing tag </%s>, expected </%s>", formatXMLName(t.Name), formatXMLName(top))
			}
			if collectingUpAxis && top.Local == "up_axis" {
				raw := strings.TrimSpace(upAxisBuf.String())
				switch UpAxis(raw) {
				case UpAxisY, UpAxisZ, UpAxisX:
					scene.UpAxis = UpAxis(raw)
				default:
					return nil, fmt.Errorf("collada: invalid <up_axis> value %q (expected Y_UP, Z_UP, or X_UP)", raw)
				}
				collectingUpAxis = false
			}
			if top.Local == "visual_scene" {
				currentVisualScene = nil
			}
			stack = stack[:len(stack)-1]
		}
	}

	if len(stack) != 0 {
		return nil, fmt.Errorf("collada: unclosed element <%s>", formatXMLName(stack[len(stack)-1]))
	}
	if scene.ActiveScene != "" {
		if _, ok := scene.VisualScenes[scene.ActiveScene]; !ok {
			return nil, fmt.Errorf("collada: <instance_visual_scene url=\"#%s\"> references unknown visual_scene", scene.ActiveScene)
		}
	}
	return scene, nil
}

func checkUnsupportedAssetChild(name xml.Name) error {
	switch name.Local {
	case "contributor", "created", "modified", "unit", "keywords", "revision", "subject", "title":
		// Informational asset metadata allowed when empty or handled elsewhere; reject if unexpected.
		return fmt.Errorf("collada: unsupported <asset> child element <%s>", formatXMLName(name))
	default:
		return fmt.Errorf("collada: unsupported <asset> child element <%s>", formatXMLName(name))
	}
}

func formatXMLName(n xml.Name) string {
	if n.Space != "" {
		return n.Space + ":" + n.Local
	}
	return n.Local
}
