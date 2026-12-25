#pragma once
#include <string>

namespace cxxkit {
class Counter {
public:
    Counter() : value_(0) {}
    void bump(int by) { value_ += by; }
    int value() const { return value_; }
    std::string label() const;
private:
    int value_;
};
}
