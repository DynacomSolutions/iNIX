#include "CxxKit.hpp"

std::string cxxkit::Counter::label() const { return "counter=" + std::to_string(value_); }
